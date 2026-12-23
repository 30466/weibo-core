"""Use a single visible Weibo tab for concurrent lookup and detail work."""
import asyncio
import json
import sys
from urllib.parse import urlencode

from browser_runtime import launch_options
from playwright.async_api import async_playwright

FETCH = """async ({path, params, method, data, headers}) => {
  const url = new URL(path, location.origin)
  url.search = new URLSearchParams(params)
  const token = document.cookie.match(/(?:^|; *)XSRF-TOKEN=([^;]+)/)?.[1] || ''
  const panel = document.getElementById('weibo-core-status') || document.createElement('div')
  panel.id = 'weibo-core-status'
  panel.style.cssText = 'position:fixed;top:70px;right:20px;z-index:2147483647;background:white;color:black;padding:12px;box-shadow:0 2px 8px #888;font:14px/2 sans-serif'
  document.body.append(panel)
  const line = document.createElement('div')
  const label = path.split('/').pop() + ' ' + (params.id || params.uid || params.q || '')
  line.textContent = label + ' …'
  panel.prepend(line)
  if (panel.children.length > 12) panel.lastElementChild.remove()
  try {
    const r = await fetch(url, {method, body:data, credentials:'same-origin',
      headers:{'X-XSRF-TOKEN':token, 'X-Requested-With':'XMLHttpRequest', ...headers},
      signal:AbortSignal.timeout(30000)})
    line.textContent = label + ' HTTP ' + r.status
    if (!r.ok) line.style.color = '#bc2020'
    return {status:r.status, body:await r.text()}
  } catch {
    line.textContent = label + ' 加载失败'
    throw new Error('Browser request failed')
  }
}"""


async def handle(context, page, job):
    result = {"id": job["id"]}
    try:
        if job["path"] == "https://s.weibo.com/user":
            tab = await context.new_page()
            try:
                response = await tab.goto(job["path"] + "?" + urlencode(job["params"]))
                result.update(status=response.status, body=await response.text())
            finally:
                await tab.close()
        else:
            if job["path"] not in ("/ajax/side/search", "/ajax/profile/info", "/ajax/statuses/show",
                                   "/ajax/statuses/longtext", "/tv/api/component"):
                raise ValueError("unsupported path")
            if not page.url.startswith("https://weibo.com/"):
                raise ValueError("unexpected origin")
            result.update(await page.evaluate(FETCH, job))
    except Exception as error:
        result["error"] = type(error).__name__
    print(json.dumps(result), flush=True)


async def main():
    cookie = json.loads(sys.stdin.readline())
    cookies = []
    for part in cookie.split(";"):
        name, sep, value = part.strip().partition("=")
        if name and sep:
            cookies.append(dict(name=name, value=value, domain=".weibo.com", path="/", secure=True))
    async with async_playwright() as p:
        browser = await p.chromium.launch(**launch_options(p.chromium))
        try:
            context = await browser.new_context()
            await context.add_cookies(cookies)
            page = await context.new_page()
            await page.goto("https://weibo.com/", wait_until="domcontentloaded")
            await page.wait_for_timeout(900)
            tasks = set()
            while line := await asyncio.to_thread(sys.stdin.readline):
                task = asyncio.create_task(handle(context, page, json.loads(line)))
                tasks.add(task)
                task.add_done_callback(tasks.discard)
            await asyncio.gather(*tasks)
        finally:
            await browser.close()


if __name__ == "__main__":
    asyncio.run(main())
