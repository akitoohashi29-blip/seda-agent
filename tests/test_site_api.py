#!/usr/bin/env python3
"""Regression tests for the fast site API layer.

Run with:  python -m unittest discover -s tests -v
No network is needed: a small local HTTP server stands in for the site.
"""

from __future__ import annotations

import json
import os
import sys
import tempfile
import threading
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import site_api  # noqa: E402


class MockSite:
    """State shared with the request handler."""

    hits = 0
    counts = 0
    last_query = ""
    last_body = None
    last_token = ""


class Handler(BaseHTTPRequestHandler):
    server_version = "SiteApiTest/1.0"

    def log_message(self, *_args):
        pass

    def _json(self, payload, code=200):
        raw = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)

    def do_GET(self):
        parsed = urlparse(self.path)
        params = parse_qs(parsed.query)
        MockSite.hits += 1
        MockSite.last_query = (params.get("q") or [""])[0]
        if parsed.path == "/api/search":
            self._json({
                "data": {
                    "products": [
                        {
                            "title_fa": "Sample phone",
                            "default_variant": {
                                "price": {"selling_price": 12345000},
                            },
                            "url": {"uri": "/product/1"},
                            "images": {
                                "main": {
                                    "url": [
                                        "https://cdn.example.com/phone.jpg"
                                    ],
                                },
                            },
                        },
                        {
                            "title_fa": "Sample cover",
                            "default_variant": {
                                "price": {"selling_price": 2500000},
                            },
                            "url": {"uri": "/product/2"},
                        },
                    ],
                    "pager": {"total_items": 2},
                },
            })
            return
        if parsed.path == "/api/count":
            MockSite.counts += 1
            self._json({"count": MockSite.counts})
            return
        if parsed.path == "/api/auth":
            MockSite.last_token = self.headers.get("X-Token", "")
            self._json({"items": [{"name": "private result"}]})
            return
        self._json({"error": "not found"}, 404)

    def do_POST(self):
        parsed = urlparse(self.path)
        length = int(self.headers.get("Content-Length") or 0)
        raw = self.rfile.read(length) if length else b"{}"
        try:
            MockSite.last_body = json.loads(raw.decode("utf-8"))
        except Exception:
            MockSite.last_body = None
        MockSite.hits += 1
        if parsed.path == "/api/echo":
            text = (MockSite.last_body or {}).get("text", "")
            self._json({"items": [{"name": text}]})
            return
        self._json({"error": "not found"}, 404)


class SiteApiTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        cls.thread = threading.Thread(target=cls.server.serve_forever,
                                      daemon=True)
        cls.thread.start()
        port = cls.server.server_address[1]
        cls.recipe = {
            "sites": {
                "mock": {
                    "label": "MockSite",
                    "aliases": ["mock", "mock site"],
                    "base_url": f"http://127.0.0.1:{port}/api/",
                    "allow_private": True,
                    "headers": {"Accept": "application/json"},
                    "actions": {
                        "search": {
                            "tool": "mock_search",
                            "description": "Search the mock site.",
                            "path": "search",
                            "params": {"q": "{query}", "page": "{page}"},
                            "schema": {
                                "query": {"type": "string"},
                                "page": {
                                    "type": "integer",
                                    "default": 1,
                                    "minimum": 1,
                                },
                            },
                            "required": ["query"],
                            "collection": "data.products",
                            "count_path": "data.pager.total_items",
                            "fields": {
                                "title": {"path": "title_fa"},
                                "price": {
                                    "path": "default_variant.price.selling_price",
                                    "div": 10,
                                    "comma": True,
                                    "suffix": " تومان",
                                },
                                "url": {
                                    "path": "url.uri",
                                    "prefix": "https://example.com",
                                },
                                "image": {
                                    "path": "images.main.url[0]",
                                },
                            },
                            "format": "{title} — {price}",
                            "link": "{url}",
                            "limit": 2,
                            "cache_seconds": 60,
                            "command": {
                                "aliases": ["search", "find", "سرچ"],
                                "query": "query",
                            },
                        },
                        "count": {
                            "tool": "mock_count",
                            "path": "count",
                            "params": {"q": "{query}"},
                            "schema": {"query": {"type": "string"}},
                            "required": ["query"],
                            "fields": {"count": {"path": "count"}},
                            "format": "{count}",
                            "cache_seconds": 60,
                        },
                        "auth": {
                            "tool": "mock_auth",
                            "path": "auth",
                            "schema": {},
                            "auth": {
                                "env": "SITE_API_TEST_TOKEN",
                                "header": "X-Token",
                            },
                            "collection": "items",
                            "fields": {"name": {"path": "name"}},
                            "format": "{name}",
                            "read": True,
                            "direct": True,
                        },
                        "echo": {
                            "tool": "mock_echo",
                            "description": "Write a value to the mock site.",
                            "method": "POST",
                            "path": "echo",
                            "body": {"text": "{text}"},
                            "schema": {"text": {"type": "string"}},
                            "required": ["text"],
                            "collection": "items",
                            "fields": {"name": {"path": "name"}},
                            "format": "{name}",
                            "read": False,
                            "direct": False,
                            "risky": True,
                        },
                    },
                },
                "blocked": {
                    "label": "Blocked",
                    "base_url": f"http://127.0.0.1:{port}/api/",
                    "actions": {
                        "search": {
                            "tool": "blocked_search",
                            "path": "search",
                            "params": {"q": "{query}"},
                            "schema": {"query": {"type": "string"}},
                            "required": ["query"],
                        },
                    },
                },
            },
        }
        cls.temp = tempfile.NamedTemporaryFile(
            "w", suffix=".json", delete=False, encoding="utf-8")
        json.dump(cls.recipe, cls.temp)
        cls.temp.close()
        site_api.reload(cls.temp.name)

    @classmethod
    def tearDownClass(cls):
        site_api.reload()
        try:
            import skills
            skills.register_site_tools()
        except Exception:
            pass
        try:
            os.unlink(cls.temp.name)
        except OSError:
            pass
        cls.server.shutdown()
        cls.server.server_close()
        cls.thread.join(timeout=3)

    def setUp(self):
        site_api._CACHE.clear()
        MockSite.hits = 0
        MockSite.counts = 0
        MockSite.last_query = ""
        MockSite.last_body = None
        MockSite.last_token = ""
        os.environ.pop("SITE_API_TEST_TOKEN", None)

    def context(self, confirm=True):
        class Ctx:
            config = {"site_api": {"enabled": True}}
            log = staticmethod(lambda *_args: None)

            def __init__(self):
                self.confirm = (lambda title, detail: confirm)

        return Ctx()

    def test_search_formatting_and_defaults(self):
        result = site_api.execute_tool(
            "mock_search", {"query": "hello"}, self.context())
        self.assertIn("MockSite", result)
        self.assertIn("Sample phone", result)
        self.assertIn("1,234,500 تومان", result)
        self.assertIn("Top link: https://example.com/product/1", result)
        self.assertEqual(MockSite.last_query, "hello")

    def test_zero_price_uses_default(self):
        self.assertEqual(
            site_api._field(
                {"price": 0},
                {"path": "price", "div": 10, "comma": True,
                 "suffix": " تومان", "default": "ناموجود",
                 "zero_default": True}),
            "ناموجود")

    def test_missing_required_argument(self):
        result = site_api.execute_tool("mock_search", {}, self.context())
        self.assertTrue(result.startswith("ERROR:"))
        self.assertIn("query", result)

    def test_get_cache(self):
        first = site_api.execute_tool(
            "mock_count", {"query": "same"}, self.context())
        second = site_api.execute_tool(
            "mock_count", {"query": "same"}, self.context())
        self.assertEqual(first, second)
        self.assertEqual(MockSite.counts, 1)
        third = site_api.execute_tool(
            "mock_count", {"query": "different"}, self.context())
        self.assertNotEqual(first, third)
        self.assertEqual(MockSite.counts, 2)

    def test_auth_comes_from_environment_and_is_not_cached(self):
        result = site_api.execute_tool("mock_auth", {}, self.context())
        self.assertTrue(result.startswith("ERROR:"))
        self.assertIn("SITE_API_TEST_TOKEN", result)
        self.assertEqual(MockSite.hits, 0)

        os.environ["SITE_API_TEST_TOKEN"] = "secret-one"
        result = site_api.execute_tool("mock_auth", {}, self.context())
        self.assertNotIn("ERROR:", result)
        self.assertIn("private result", result)
        self.assertEqual(MockSite.last_token, "secret-one")

        os.environ["SITE_API_TEST_TOKEN"] = "secret-two"
        site_api.execute_tool("mock_auth", {}, self.context())
        self.assertEqual(MockSite.last_token, "secret-two")
        self.assertEqual(MockSite.hits, 2)

    def test_risky_post_requires_confirmation(self):
        declined = site_api.execute_tool(
            "mock_echo", {"text": "hello"}, self.context(confirm=False))
        self.assertIn("declined", declined)
        self.assertEqual(MockSite.hits, 0)

        accepted = site_api.execute_tool(
            "mock_echo", {"text": "hello"}, self.context(confirm=True))
        self.assertIn("hello", accepted)
        self.assertEqual(MockSite.last_body, {"text": "hello"})
        self.assertEqual(MockSite.hits, 1)

    def test_private_hosts_are_blocked_by_default(self):
        result = site_api.execute_tool(
            "blocked_search", {"query": "x"}, self.context())
        self.assertTrue(result.startswith("ERROR:"))
        self.assertIn("private", result)
        self.assertEqual(MockSite.hits, 0)

    def test_url_safety(self):
        with self.assertRaises(site_api.ApiError):
            site_api._safe_url("http://127.0.0.1/")
        with self.assertRaises(site_api.ApiError):
            site_api._safe_url("file:///etc/passwd")
        with self.assertRaises(site_api.ApiError):
            site_api._safe_url("http://localhost/")
        self.assertEqual(
            site_api._safe_url("http://localhost/", {"allow_private": True}),
            "http://localhost/")
        self.assertEqual(
            site_api._safe_url("https://example.com/x"), "https://example.com/x")

    def test_dynamic_tool_registration(self):
        import skills

        skills.register_site_tools()
        self.assertIn("mock_search", skills.TOOLS)
        self.assertIn("mock_search", site_api.read_tools())
        self.assertIn("mock_search", site_api.direct_tools())
        self.assertIn("mock_echo", site_api.risky_tools())
        specs = {spec["function"]["name"]: spec
                 for spec in skills.tool_specs()}
        self.assertIn("mock_search", specs)
        params = specs["mock_search"]["function"]["parameters"]
        self.assertEqual(params["required"], ["query"])
        self.assertIn("page", params["properties"])

    def test_fast_command_matching(self):
        self.assertEqual(
            site_api.match_command("search mock site for hello"),
            ("mock_search", {"query": "hello"}))
        self.assertEqual(
            site_api.match_command("mock site hello"),
            ("mock_search", {"query": "hello"}))
        self.assertEqual(
            site_api.match_command(
                "توی سرچ بار دیجی‌کالا بنویس S22 اولترا"),
            ("digikala_search", {"query": "s22 اولترا"}))
        self.assertEqual(
            site_api.match_command("search youtube for lofi hip hop"),
            ("youtube_search", {"query": "lofi hip hop"}))
        self.assertIsNone(site_api.match_command("open youtube"))
        self.assertIsNone(site_api.match_command("یوتیوب رو باز کن"))
        self.assertIsNone(site_api.match_command("mock site"))
        self.assertIsNone(site_api.match_command("قیمت S22 اولترا"))

    def test_unknown_tool_and_disabled_config(self):
        self.assertIn("unknown", site_api.execute_tool(
            "missing_tool", {}, self.context()).lower())
        ctx = self.context()
        ctx.config = {"site_api": {"enabled": False}}
        self.assertIn("disabled", site_api.execute_tool(
            "mock_search", {"query": "x"}, ctx).lower())


if __name__ == "__main__":
    unittest.main(verbosity=2)
