"""Prefer cached Chromium, then use system Chrome with a temporary profile."""
import os
import sys
from pathlib import Path

from playwright.async_api import Error as AsyncError
from playwright.sync_api import Error as SyncError


def candidates(chromium):
    expected = Path(chromium.executable_path)
    revision = next((p for p in expected.parents if p.name.startswith("chromium-")
                     and p.name[9:].isdigit()), None)
    if revision is None:
        return
    # Derive the active cache from Playwright, including PLAYWRIGHT_BROWSERS_PATH.
    root = revision.parent.resolve()
    relative = expected.relative_to(revision)
    legacy = {
        "darwin": "chrome-mac/Chromium.app/Contents/MacOS/Chromium",
        "win32": "chrome-win/chrome.exe",
    }.get(sys.platform, "chrome-linux/chrome")
    other = sorted((p for p in root.glob("chromium-*")
                    if p.name[9:].isdigit() and p.name != revision.name),
                   key=lambda p: int(p.name[9:]), reverse=True)
    seen = set()
    for folder in [revision, *other]:
        if folder.is_symlink():
            continue
        for suffix in (relative, legacy):
            path = (folder / suffix).resolve()
            if (path not in seen and folder.resolve() in path.parents
                    and path.is_file() and os.access(path, os.X_OK)):
                seen.add(path)
                yield path


def unavailable():
    return RuntimeError('缓存 Chromium 和系统 Chrome 均无法启动。请执行：'
                        f'"{sys.executable}" -m playwright install chromium')


def launch_browser(chromium):
    for path in candidates(chromium):
        try:
            browser = chromium.launch(headless=False, executable_path=str(path))
        except SyncError:
            print(f"Chromium 启动失败：{path}", file=sys.stderr)
            continue
        print(f"已启动 Chromium：{path}", file=sys.stderr)
        return browser
    try:
        browser = chromium.launch(headless=False, channel="chrome")
    except SyncError as error:
        raise unavailable() from error
    print("已启动系统 Chrome（临时配置）", file=sys.stderr)
    return browser


async def launch_browser_async(chromium):
    for path in candidates(chromium):
        try:
            browser = await chromium.launch(headless=False, executable_path=str(path))
        except AsyncError:
            print(f"Chromium 启动失败：{path}", file=sys.stderr)
            continue
        print(f"已启动 Chromium：{path}", file=sys.stderr)
        return browser
    try:
        browser = await chromium.launch(headless=False, channel="chrome")
    except AsyncError as error:
        raise unavailable() from error
    print("已启动系统 Chrome（临时配置）", file=sys.stderr)
    return browser


if __name__ == "__main__":
    from playwright.sync_api import sync_playwright

    with sync_playwright() as playwright:
        print("Python", sys.executable)
        print("配套 Chromium", playwright.chromium.executable_path)
        browser = launch_browser(playwright.chromium)
        try:
            page = browser.new_page()
            page.set_content("<h1>weibo-core · Browser OK</h1>")
            print("启动成功", browser.version)
            page.wait_for_timeout(2000)
        finally:
            browser.close()
