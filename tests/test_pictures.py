#!/usr/bin/env python3
"""Tests for the official-picture gallery builder.

Run with:  python -m unittest discover -s tests -v
"""

from __future__ import annotations

import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import pictures  # noqa: E402


class PictureCommandTests(unittest.TestCase):
    def test_matches_obvious_picture_requests(self):
        self.assertEqual(
            pictures.match_command("عکس دیجی‌کالا S22 اولترا"),
            ("digikala_search", {"query": "s22 اولترا"}))
        self.assertEqual(
            pictures.match_command("عکس‌های دی جی کالا گوشی سامسونگ"),
            ("digikala_search", {"query": "گوشی سامسونگ"}))
        self.assertEqual(
            pictures.match_command("pictures of S22 Ultra on Digikala"),
            ("digikala_search", {"query": "s22 ultra"}))
        self.assertEqual(
            pictures.match_command("show me photos from digikala s22"),
            ("digikala_search", {"query": "s22"}))
        self.assertEqual(
            pictures.match_command("search digikala for pictures of s22"),
            ("digikala_search", {"query": "s22"}))
        self.assertEqual(
            pictures.match_command("all pictures of s22 ultra on digikala"),
            ("digikala_pictures", {"query": "s22 ultra"}))
        self.assertEqual(
            pictures.match_command("گالری عکس دیجی‌کالا s22 اولترا"),
            ("digikala_pictures", {"query": "s22 اولترا"}))

    def test_followup_uses_previous_query(self):
        self.assertEqual(
            pictures.match_command("عکس‌هاش رو نشون بده", "s22 اولترا"),
            ("digikala_search", {"query": "s22 اولترا"}))
        self.assertEqual(
            pictures.match_command("عکس دیجی‌کالا", "s22 اولترا"),
            ("digikala_search", {"query": "s22 اولترا"}))
        self.assertEqual(
            pictures.match_command("همه عکس‌هاش رو نشون بده", "s22 اولترا"),
            ("digikala_pictures", {"query": "s22 اولترا"}))
        self.assertIsNone(
            pictures.match_command("عکس‌هاش رو نشون بده", ""))
        self.assertIsNone(
            pictures.match_command("عکس S22 اولترا", "s22 اولترا"))

    def test_rejects_non_picture_requests(self):
        self.assertIsNone(pictures.match_command("عکس‌هاش رو نشون بده"))
        self.assertIsNone(pictures.match_command("عکس‌ها"))
        self.assertIsNone(pictures.match_command("open digikala pictures"))
        self.assertIsNone(pictures.match_command("دیجی‌کالا S22 اولترا"))
        self.assertIsNone(pictures.match_command("buy digikala photo"))

    def test_gallery_upscales_official_image(self):
        url = ("https://cdn.example.com/a.jpg?"
               "x-oss-process=image/resize,m_lfit,h_600,w_600/quality,q_90")
        fixed = pictures._official_url(url)
        self.assertIn("h_1200", fixed)
        self.assertIn("w_1200", fixed)
        self.assertEqual(pictures._official_url(""), "")
        self.assertEqual(pictures._official_url("javascript:alert(1)"), "")
        self.assertEqual(pictures._official_url("data:image/png;base64,xx"), "")

    def test_card_uses_small_official_image(self):
        url = ("https://cdn.example.com/a.jpg?"
               "x-oss-process=image/resize,m_lfit,h_1200,w_1200/quality,q_90")
        fixed = pictures._card_url(url)
        self.assertIn("h_240", fixed)
        self.assertIn("w_240", fixed)
        self.assertEqual(pictures._card_url(""), "")
        self.assertEqual(pictures._card_url("javascript:alert(1)"), "")

    def test_gallery_uses_official_urls_and_escapes_text(self):
        rows = [
            ("Sample phone — 1,000 تومان", {
                "title": "Sample <phone>",
                "price": "1,000 تومان",
                "url": "https://www.digikala.com/product/1",
                "image": ("https://cdn.example.com/a.jpg?"
                          "x-oss-process=image/resize,m_lfit,h_600,w_600"),
            }),
            ("Second — ناموجود", {
                "title": "Second",
                "price": "ناموجود",
                "url": "javascript:alert(1)",
                "image": "",
            }),
        ]
        old_dir = pictures.GALLERY_DIR
        with tempfile.TemporaryDirectory() as tmp:
            pictures.GALLERY_DIR = Path(tmp)
            try:
                path = pictures.build_gallery(
                    "s22 <ultra>", rows, lambda *_: None, count=2)
                page = path.read_text(encoding="utf-8")
            finally:
                pictures.GALLERY_DIR = old_dir
        self.assertIn('src="https://cdn.example.com/a.jpg?', page)
        self.assertIn("h_1200", page)
        self.assertNotIn("data:image", page)
        self.assertIn("Sample &lt;phone&gt;", page)
        self.assertIn("s22 &lt;ultra&gt;", page)
        self.assertIn("https://www.digikala.com/product/1", page)
        self.assertIn("بدون تصویر", page)
        self.assertNotIn("javascript:", page)


if __name__ == "__main__":
    unittest.main()
