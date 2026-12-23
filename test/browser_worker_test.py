"""Offline checks for the visible browser worker. Run with the Playwright interpreter."""
import runpy
import sys
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).parents[1] / "scripts"))
worker = runpy.run_path(str(Path(__file__).parents[1] / "scripts" / "weibo-browser.py"))
Timeline = worker["Timeline"]
BrowserError = worker["BrowserError"]
SEARCH = "searchProfile"
FLAGS = "&hasori=1&hasret=1&hastext=1&haspic=1&hasvideo=1&hasmusic=1"


def reply(number, ids, flags=FLAGS, uid=42, status=200, source=SEARCH):
    url = f"https://weibo.com/ajax/statuses/{source}?uid={uid}&page={number}{flags}"
    data = {"list": [{"id": i} for i in ids]}
    return SimpleNamespace(url=url, status=status, json=lambda: {"ok": 1, "data": data})


class WorkerTests(unittest.TestCase):
    def setUp(self):
        self.timeline = Timeline(Mock(), "42")
        self.timeline.source = SEARCH
        self.timeline.first_ids = [11]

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
