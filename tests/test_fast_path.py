#!/usr/bin/env python3
"""Tests for the local fast route used before Jev and the chat model.

Run with:  python -m unittest discover -s tests -v
"""

from __future__ import annotations

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import agent  # noqa: E402
import site_api  # noqa: E402


class FastPathTests(unittest.TestCase):
    def setUp(self):
        site_api.reload()

    def test_site_searches(self):
        self.assertEqual(
            agent.fast_site_command("search digikala for S22 Ultra"),
            ("digikala_search", {"query": "s22 ultra"}))
        self.assertEqual(
            agent.fast_site_command("یوتیوب lofi hip hop"),
            ("youtube_search", {"query": "lofi hip hop"}))
        self.assertEqual(
            agent.fast_site_command("توی دیجی‌کالا سرچ کن هدفون بی سیم"),
            ("digikala_search", {"query": "هدفون بی سیم"}))

    def test_picture_requests(self):
        self.assertEqual(
            agent.fast_site_command("عکس دیجی‌کالا S22 اولترا"),
            ("digikala_pictures", {"query": "s22 اولترا"}))
        self.assertEqual(
            agent.fast_site_command("pictures of S22 Ultra on Digikala"),
            ("digikala_pictures", {"query": "s22 ultra"}))
        self.assertEqual(
            agent.fast_site_command("عکس‌هاش رو نشون بده", "s22 اولترا"),
            ("digikala_pictures", {"query": "s22 اولترا"}))
        self.assertIsNone(
            agent.fast_site_command("عکس‌هاش رو نشون بده"))

    def test_navigation_is_left_to_the_model(self):
        self.assertIsNone(agent.fast_site_command("open digikala"))
        self.assertIsNone(agent.fast_site_command("یوتیوب رو باز کن"))
        self.assertIsNone(agent.fast_site_command("عکس دیجی‌کالا رو باز کن"))
        self.assertIsNone(agent.fast_site_command("buy S22 Ultra from Digikala"))


if __name__ == "__main__":
    unittest.main()
