"""Offline checks for the visible browser worker. Run with the Playwright interpreter."""
import runpy
import sys
import unittest
from tempfile import TemporaryDirectory
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).parents[1] / "scripts"))
import browser_runtime

worker = runpy.run_path(str(Path(__file__).parents[1] / "scripts" / "weibo-browser.py"))
Timeline = worker["Timeline"]
BrowserError = worker["BrowserError"]
SEARCH = "searchProfile"
FLAGS = "&hasori=1&hasret=1&hastext=1&haspic=1&hasvideo=1&hasmusic=1"


def reply(number, ids, flags=FLAGS, uid=42, status=200, source=SEARCH):
    url = f"https://weibo.com/ajax/statuses/{source}?uid={uid}&page={number}{flags}"
    data = {"list": [{"id": i} for i in ids]}
    return SimpleNamespace(url=url, status=status, json=lambda: {"ok": 1, "data": data})


class RuntimeTests(unittest.TestCase):
    def setUp(self):
        cache = TemporaryDirectory()
        self.addCleanup(cache.cleanup)
        self.root = Path(cache.name).resolve()
        self.chromium = Mock(executable_path=str(self.root / "chromium-1234/bin/browser"))

    def binary(self, revision):
        path = self.root / revision / "bin/browser"
        path.parent.mkdir(parents=True)
        path.touch(mode=0o755)
        return path

    def test_matching_revision_then_newest_cached_browser(self):
        old = self.binary("chromium-1228")
        new = self.binary("chromium-1280")
        exact = self.binary("chromium-1234")
        self.binary("chromium_headless_shell-1234")
        self.assertEqual(list(browser_runtime.candidates(self.chromium)), [exact, new, old])
        self.chromium.launch.side_effect = [browser_runtime.SyncError("failed"), "started"]
        self.assertEqual(browser_runtime.launch_browser(self.chromium), "started")
        self.chromium.launch.assert_called_with(headless=False, executable_path=str(new))

    def test_empty_cache_uses_chrome_then_reports_install_command(self):
        browser_runtime.launch_browser(self.chromium)
        self.chromium.launch.assert_called_once_with(headless=False, channel="chrome")
        self.chromium.launch.side_effect = browser_runtime.SyncError("missing")
        with self.assertRaisesRegex(RuntimeError, "install chromium"):
            browser_runtime.launch_browser(self.chromium)



class WorkerTests(unittest.TestCase):
    def setUp(self):
        self.timeline = Timeline(Mock(), "42")
        self.timeline.source = SEARCH
        self.timeline.first_ids = [11]

    def test_first_page_recovers_after_server_error(self):
        replies = iter([reply(1, [], status=500), reply(1, [12])])
        self.timeline.start = Mock(side_effect=lambda source: self.timeline.capture(next(replies)))
        self.assertEqual(self.timeline.read(SEARCH, 1)["list"], [{"id": 12}])
        self.assertEqual(self.timeline.start.call_count, 2)
        self.timeline.page.wait_for_timeout.assert_any_call(1000)

    def test_first_page_retry_budget_and_denials(self):
        for status, attempts in [(503, 3), (414, 1), (429, 1), (403, 1)]:
            with self.subTest(status=status):
                self.timeline.start = Mock(side_effect=lambda source:
                                           self.timeline.capture(reply(1, [], status=status)))
                with self.assertRaisesRegex(BrowserError, f"HTTP {status}"):
                    self.timeline.read(SEARCH, 1)
                self.assertEqual(self.timeline.start.call_count, attempts)
        self.timeline.page.wait_for_timeout.assert_any_call(2000)

    def test_later_page_does_not_restart_from_first(self):
        self.timeline.capture(reply(2, [], status=500))
        with self.assertRaisesRegex(BrowserError, "HTTP 500"):
            self.timeline.read(SEARCH, 2)
        self.timeline.page.wait_for_timeout.assert_not_called()

    def test_duplicate_page_and_other_source_ignored(self):
        for response in (reply(1, [11]), reply(2, [12], source="mymblog"), reply(2, [13])):
            self.timeline.capture(response)
        self.assertEqual(self.timeline.read(SEARCH, 2)["list"], [{"id": 13}])

    def test_no_silent_gaps_or_denials(self):
        for response in (reply(1, [12]), reply(3, []), reply(2, [], uid=12),
                         reply(2, [], flags=""), reply(2, [], status=414)):
            with self.subTest(response=response), self.assertRaises(BrowserError):
                self.timeline.capture(response)
                self.timeline.read(SEARCH, 2)

    def test_empty_list_is_a_valid_last_page(self):
        self.timeline.capture(reply(2, []))
        self.assertEqual(self.timeline.read(SEARCH, 2)["list"], [])

    def test_timeout_alone_does_not_imply_exhaustion(self):
        footer = self.timeline.page.get_by_text.return_value.first
        footer.is_visible.return_value = False
        with patch("time.monotonic", side_effect=[0, 21]), self.assertRaises(BrowserError):
            self.timeline.read(SEARCH, 2)
        footer.is_visible.return_value = True
        with patch("time.monotonic", side_effect=[0, 21]):
            self.assertEqual(self.timeline.read(SEARCH, 2), {"list": []})

    def test_guest_sub_does_not_finish_login(self):
        page = Mock(url="https://weibo.com/newlogin")
        context = Mock()
        context.cookies.return_value = [{"name": "SUB", "value": "fixture"}]
        page.wait_for_timeout.side_effect = lambda _: setattr(page, "url", "https://weibo.com/")
        self.assertEqual(worker["login"](context, page, 1), "SUB=fixture")
        page.wait_for_timeout.assert_called_once()


if __name__ == "__main__":
    unittest.main()
