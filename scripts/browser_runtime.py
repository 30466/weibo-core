"""Launch settings shared by the sync and async Playwright workers."""
import sys
from pathlib import Path


def launch_options(chromium):
    if Path(chromium.executable_path).is_file():
        return {"headless": False}
    print('未找到配套 Chromium，尝试系统 Chrome。安装命令：'
          f'"{sys.executable}" -m playwright install chromium', file=sys.stderr)
    return {"headless": False, "channel": "chrome"}


if __name__ == "__main__":
    from playwright.sync_api import sync_playwright

    with sync_playwright() as playwright:
        chromium = playwright.chromium
        print("Python", sys.executable)
        print("Chromium", chromium.executable_path)
        options = launch_options(chromium)
        browser = chromium.launch(**options)
        try:
            page = browser.new_page()
            page.set_content("<h1>weibo-core · Browser OK</h1>")
            print("启动成功", options.get("channel", "chromium"), browser.version)
            page.wait_for_timeout(2000)
        finally:
            browser.close()
