"""Visible, isolated browser. Only exchange credentials and JSON via private pipes."""
import json
import sys
import time
from collections import deque
from urllib.parse import parse_qs, urlsplit

from browser_runtime import launch_browser
from playwright.sync_api import sync_playwright


class BrowserError(Exception):
    pass


class ListingHttpError(BrowserError):
    def __init__(self, status, prefix=""):
        self.status = status
        super().__init__(f"{prefix}HTTP {status}")


def login(context, page, seconds):
    page.goto("https://passport.weibo.com/sso/signin?entry=miniblog&source=miniblog&url=https://weibo.com/",
              wait_until="domcontentloaded")
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        cookies = {c["name"]: c["value"] for c in context.cookies("https://weibo.com/")}
        # The guest landing page also sets SUB. Wait for the official return
        # navigation and verify the resulting session in Node before saving.
        url = urlsplit(page.url)
        if url.hostname == "weibo.com" and url.path != "/newlogin" and cookies.get("SUB"):
            return "; ".join(f"{k}={v}" for k, v in cookies.items())
        page.wait_for_timeout(500)
    raise BrowserError("浏览器登录超时")


class Timeline:
    def __init__(self, page, uid):
        self.page = page
        self.uid = uid
        self.pending = deque()
        self.source = ""
        page.on("response", self.capture)

    def capture(self, response):
        url = urlsplit(response.url)
        if url.hostname == "weibo.com" and url.path == "/ajax/statuses/" + self.source:
            self.pending.append((response, parse_qs(url.query)))

    def start(self, source):
        self.source = source
        self.pending.clear()
        url = "https://weibo.com/u/" + self.uid
        if source != "searchProfile":
            self.page.goto(url, wait_until="domcontentloaded")
            return
        # Wait for the initial timeline to finish updating the page counter.
        with self.page.expect_response(lambda r: urlsplit(r.url).path == "/ajax/statuses/mymblog",
                                       timeout=20000) as initial:
            self.page.goto(url, wait_until="domcontentloaded")
        if initial.value.status != 200:
            raise ListingHttpError(initial.value.status, "主页初始化 ")
        initial.value.body()
        self.page.wait_for_timeout(800)
        field = self.page.locator('input[placeholder^="搜索"][placeholder$="的微博"]')
        field.click(timeout=15000)
        field.locator("../..").locator("i.woo-font--caretDown").click(timeout=5000)
        self.page.get_by_text("搜索", exact=True).click(timeout=5000)

    def read(self, source, number):
        # Only the first page can be restarted without losing a scroll cursor.
        if number != 1:
            return self._read_page(source, number)
        for attempt in range(3):
            try:
                return self._read_page(source, number)
            except ListingHttpError as exc:
                if exc.status not in (500, 502, 503, 504) or attempt == 2:
                    raise
                delay = 2 ** attempt
                label = "高级搜索" if source == "searchProfile" else "主页"
                print(f"UID {self.uid} {label}第 1 页：{exc}，{delay} 秒后重试（{attempt + 2}/3）",
                      file=sys.stderr)
                self.page.wait_for_timeout(delay * 1000)

    def _read_page(self, source, number):
        if number == 1:
            self.start(source)
        deadline = time.monotonic() + 20
        nudged = False
        while True:
            while not self.pending:
                if time.monotonic() >= deadline:
                    if number > 1 and self.page.get_by_text("没有更多内容了~去其他页面看看吧", exact=True).first.is_visible():
                        if self.pending:
                            continue
                        print("网页明确显示没有更多内容", file=sys.stderr)
                        return {"list": []}
                    raise BrowserError("20 秒内未收到下一页，请检查浏览器是否提示验证或加载失败")
                if number > 1 and not nudged and time.monotonic() > deadline - 13:
                    # Re-enter the scroll trigger if layout shifted while media loaded.
                    nudged = True
                    self.page.bring_to_front()
                    self.page.evaluate("window.scrollBy(0, -window.innerHeight)")
                    self.page.wait_for_timeout(350)
                    continue
                if number > 1:
                    self.page.evaluate("window.scrollTo(0, document.documentElement.scrollHeight)")
                self.page.wait_for_timeout(250)
            response, query = self.pending.popleft()
            if response.status != 200:
                raise ListingHttpError(response.status)
            if query.get("uid") != [self.uid]:
                raise BrowserError("网页返回的账号或页码与预期不符")
            if source == "searchProfile" and any(query.get(k) != ["1"] for k in
                    ("hasori", "hasret", "hastext", "haspic", "hasvideo", "hasmusic")):
                raise BrowserError("高级搜索未包含全部六个选项")
            body = response.json()
            data = body.get("data")
            if body.get("ok") != 1 or not isinstance(data, dict) or not isinstance(data.get("list"), list):
                raise BrowserError("网页未返回有效列表，请查看登录状态或页面提示")
            ids = [item.get("id", item.get("mid")) for item in data["list"]]
            # Submitting the search form can trigger two identical first pages.
            if number == 2 and query.get("page") == ["1"] and ids == self.first_ids:
                if time.monotonic() >= deadline:
                    raise BrowserError("网页重复返回第一页")
                continue
            if query.get("page") != [str(number)]:
                raise BrowserError(f"网页分页不连续，期望 {number}，实际 {query.get('page')}")
            if number == 1:
                self.first_ids = ids
                self.page.wait_for_timeout(600)
            return data


def run(context, page):
    config = json.loads(sys.stdin.readline())
    if "login" in config:
        print(json.dumps({"cookie": login(context, page, config["login"])}), flush=True)
        return
    cookies = []
    for part in config["cookie"].split(";"):
        name, sep, value = part.strip().partition("=")
        if name and sep:
            cookies.append(dict(name=name, value=value, domain=".weibo.com", path="/", secure=True))
    context.add_cookies(cookies)
    timeline = Timeline(page, config["uid"])
    for line in sys.stdin:
        source, number = json.loads(line)
        try:
            data = timeline.read(source, number)
        except Exception:
            print(f"{source} 第 {number} 页加载失败", file=sys.stderr)
            raise
        # Escape Unicode line separators to preserve one JSON record per line.
        print(json.dumps({"data": data}), flush=True)


def main():
    with sync_playwright() as playwright:
        browser = launch_browser(playwright.chromium)
        try:
            context = browser.new_context()
            page = context.new_page()
            try:
                run(context, page)
            except Exception as exc:
                message = str(exc) if isinstance(exc, BrowserError) else type(exc).__name__
                print(json.dumps({"error": message}), flush=True)
                if not page.is_closed():
                    print(f"浏览器操作失败，{message}。窗口保留 30 秒供检查。", file=sys.stderr)
                    try:
                        page.wait_for_timeout(30000)
                    except Exception:
                        pass
        finally:
            browser.close()


if __name__ == "__main__":
    if sys.stdout.isatty():
        sys.exit("请通过 weibo CLI 使用此脚本")
    main()
