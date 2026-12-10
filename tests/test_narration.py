#!/usr/bin/env python3
"""Tests for short spoken action lines and completion lines."""

from __future__ import annotations

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import narration  # noqa: E402


class NarrationTests(unittest.TestCase):
    cfg = {"address_as": "sir"}

    def test_search_line_names_site_and_product(self):
        line = narration.action("digikala_search",
                                {"query": "S25 Ultra"}, self.cfg)
        self.assertIn("Digikala", line)
        self.assertIn("S25 Ultra", line)
        self.assertIn("sir", line)

    def test_foreign_script_query_is_not_mangled(self):
        line = narration.action("digikala_search",
                                {"query": "اس ۲۵ اولترا"}, self.cfg)
        self.assertEqual(line, "I'm searching Digikala, sir.")
        line = narration.action("digikala_search",
                                {"query": "S25 Ultra"}, self.cfg, rtl=True)
        self.assertIn("S25 Ultra", line)
        self.assertIn("قربان", line)

    def test_page_line_uses_short_site_name(self):
        line = narration.action(
            "browser_navigate", {"url": "https://www.youtube.com/watch?v=1"},
            self.cfg)
        self.assertIn("YouTube", line)
        self.assertIn("sir", line)
        self.assertNotIn("https://", line)

    def test_persian_lines_use_persian_address(self):
        line = narration.action("digikala_search",
                                {"query": "اس ۲۵ اولترا"}, self.cfg,
                                rtl=True)
        self.assertIn("دیجی‌کالا", line)
        self.assertIn("قربان", line)
        page = narration.completion("page", self.cfg, rtl=True)
        self.assertIn("قربان", page)

    def test_address_can_be_disabled(self):
        line = narration.completion("page", {"address_as": ""})
        self.assertEqual(line, "It's open and ready on your PC.")
        self.assertNotIn("sir", line)

    def test_completion_lines_match_the_persona(self):
        self.assertEqual(
            narration.completion("price", self.cfg),
            "Here's the price, sir. The details are on the screen.")
        self.assertEqual(
            narration.completion("page", self.cfg),
            "It's open and ready on your PC, sir.")
        self.assertEqual(
            narration.completion("done", self.cfg),
            "Done, sir. The result is on the screen.")

    def test_ack_is_short_and_friendly(self):
        line = narration.ack(self.cfg)
        self.assertIn("sir", line)
        self.assertIn(line, {
            "I'm on it, sir.", "Right away, sir.", "Got it, sir.",
        })

    def test_typed_text_and_shell_commands_are_not_spoken(self):
        typed = narration.action("browser_type",
                                 {"text": "my-secret-password"}, self.cfg)
        shell = narration.action(
            "run_shell", {"command": "curl -H 'Authorization: secret'"}, self.cfg)
        self.assertNotIn("my-secret-password", typed)
        self.assertNotIn("secret", shell)
        self.assertIn("sir", typed)
        self.assertIn("sir", shell)

    def test_hints_choose_the_right_completion(self):
        self.assertEqual(narration.hint("digikala_search"), "price")
        self.assertEqual(narration.hint("digikala_pictures"), "pictures")
        self.assertEqual(narration.hint("browser_navigate"), "page")
        self.assertEqual(narration.hint("open_app"), "page")
        self.assertEqual(narration.hint("youtube_search"), "search")
        self.assertEqual(narration.hint("write_file"), "write")
        self.assertEqual(narration.hint("get_datetime"), "")
        self.assertEqual(narration.hint("run_shell", "ERROR: nope"), "error")
        self.assertEqual(
            narration.hint("digikala_search",
                           "No Digikala products matched 'S25 Ultra'."), "")

    def test_open_commands_are_distinguished_from_questions(self):
        self.assertTrue(narration.is_open_command("open Chrome"))
        self.assertTrue(narration.is_open_command("go to digikala.com"))
        self.assertTrue(narration.is_open_command("کروم را باز کن"))
        self.assertFalse(narration.is_open_command(
            "what is the price on this page?"))
        self.assertFalse(narration.is_open_command(
            "open the page and tell me the price"))
        self.assertFalse(narration.is_open_command("search Digikala for S25"))

    def test_site_names_are_human_readable(self):
        self.assertEqual(narration.site_name("digikala.com"), "Digikala")
        self.assertEqual(
            narration.site_name("https://www.youtube.com/watch?v=1"),
            "YouTube")
        self.assertEqual(narration.site_name(""), "")

    def test_stray_honorifics_are_removed_from_old_answers(self):
        self.assertEqual(
            narration.strip_address("Here's the price, sir. Want the link?"),
            "Here's the price. Want the link?")
        self.assertEqual(
            narration.strip_address("Sir, the page is open."),
            "the page is open.")
        self.assertEqual(
            narration.strip_address("قربان، قیمت پیدا شد."),
            "قیمت پیدا شد.")
        self.assertEqual(
            narration.strip_address("قیمت پیدا شد، قربان."),
            "قیمت پیدا شد.")
        # Real titles and normal mentions survive.
        self.assertEqual(
            narration.strip_address("Sir Isaac Newton was a physicist."),
            "Sir Isaac Newton was a physicist.")
        self.assertEqual(narration.strip_address(""), "")


if __name__ == "__main__":
    unittest.main()
