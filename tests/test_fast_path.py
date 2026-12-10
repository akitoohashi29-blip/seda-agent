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
import skills  # noqa: E402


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
            ("digikala_search", {"query": "s22 اولترا"}))
        self.assertEqual(
            agent.fast_site_command("pictures of S22 Ultra on Digikala"),
            ("digikala_search", {"query": "s22 ultra"}))
        self.assertEqual(
            agent.fast_site_command("عکس‌هاش رو نشون بده", "s22 اولترا"),
            ("digikala_search", {"query": "s22 اولترا"}))
        self.assertIsNone(
            agent.fast_site_command("عکس‌هاش رو نشون بده"))

    def test_navigation_is_left_to_the_model(self):
        self.assertIsNone(agent.fast_site_command("open digikala"))
        self.assertIsNone(agent.fast_site_command("یوتیوب رو باز کن"))
        self.assertIsNone(agent.fast_site_command("عکس دیجی‌کالا رو باز کن"))
        self.assertIsNone(agent.fast_site_command("buy S22 Ultra from Digikala"))

    def test_known_apps_are_recognized_for_the_local_open_path(self):
        from intent import parse_local

        intent = parse_local("open notepad", allow_shell=False)
        self.assertEqual(intent.tool, "open_app")
        self.assertTrue(skills.known_app(intent.args["name"]))
        self.assertTrue(skills.known_app("ماشین حساب"))
        self.assertFalse(skills.known_app("youtube"))
        self.assertFalse(skills.known_app("my random app"))

    def test_jev_prefilter_skips_commands_without_task_keywords(self):
        catalog = [{
            "description": "open notepad",
            "examples": ["launch notepad"],
            "details": ["notepad"],
        }]
        self.assertTrue(agent.catalog_may_match("open notepad", catalog))
        self.assertTrue(agent.catalog_may_match(
            "please launch Notepad for me", catalog))
        self.assertFalse(agent.catalog_may_match(
            "what is the capital of France?", catalog))
        self.assertFalse(agent.catalog_may_match(
            "hey, how is your day going?", catalog))
        self.assertFalse(agent.catalog_may_match("thanks", catalog))


if __name__ == "__main__":
    unittest.main()
