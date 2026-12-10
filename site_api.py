#!/usr/bin/env python3
"""Fast per-site API skills.

A site is described declaratively: a base URL, one or more actions, request
templates, and a small extraction recipe. Built-ins cover Digikala and YouTube;
``api_skills.json`` can add or override sites without touching code.

API keys are never stored in this file or in the learned task memory. Auth
headers/query parameters are read from environment variables at call time.

The browser remains the fallback for sites without an API skill and for tasks
that genuinely need a page (login, checkout, clicking a specific element).
"""

from __future__ import annotations

import copy
import hashlib
import html
import http.cookiejar
import ipaddress
import json
import os
import re
import ssl
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

try:
    import certifi
except Exception:  # pragma: no cover - certifi is optional at runtime
    certifi = None

BASE = Path(__file__).resolve().parent
DEFAULT_PATH = BASE / "api_skills.json"
DEFAULT_UA = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
    "AppleWebKit/537.36 (KHTML, like Gecko) "
    "Chrome/131.0.0.0 Safari/537.36"
)
MAX_BODY = 8 * 1024 * 1024
CACHE_LIMIT = 24  # YouTube responses are ~2 MB, so keep the cache modest
_PLACEHOLDER = re.compile(r"\{([A-Za-z_][A-Za-z0-9_]*)\}")
_PRIVATE_HOSTS = {"localhost", "localhost.localdomain", "ip6-localhost"}
_OPENERS: dict = {}
_CACHE: dict = {}
_CACHE_LOCK = threading.Lock()


# ---------------------------------------------------------------------------
# built-in site recipes
# ---------------------------------------------------------------------------
BUILTIN_SITES = {
    "digikala": {
        "label": "Digikala",
        "aliases": [
            "digikala", "digi kala", "دیجی کالا", "دیجی‌کالا", "دی جی کالا",
        ],
        "base_url": "https://api.digikala.com/discovery/api/v1/",
        "headers": {
            "Accept": "application/json",
            "Accept-Language": "fa-IR,fa;q=0.9,en;q=0.7",
            "Referer": "https://www.digikala.com/",
        },
        "actions": {
            "search": {
                "tool": "digikala_search",
                "description": (
                    "Search Digikala products and return titles and current "
                    "prices. Use this for any Digikala product search instead "
                    "of opening Chrome. Query can be Persian or English."
                ),
                "method": "GET",
                "path": "search",
                "params": {"q": "{query}", "page": "{page}"},
                "schema": {
                    "query": {
                        "type": "string",
                        "description": "Product words, e.g. 'S22 Ultra' or "
                                       "'هدفون بی سیم'.",
                    },
                    "page": {
                        "type": "integer",
                        "minimum": 1,
                        "default": 1,
                        "description": "Result page, default 1.",
                    },
                },
                "required": ["query"],
                "collection": "data.products",
                "count_path": "data.pager.total_items",
                "fields": {
                    "title": {
                        "path": "title_fa",
                        "strip": True,
                        "max_chars": 120,
                        "default": "محصول دیجی‌کالا",
                    },
                    "price": {
                        "path": [
                            "default_variant.price.selling_price",
                            "price.selling_price",
                        ],
                        "div": 10,
                        "comma": True,
                        "suffix": " تومان",
                        "default": "ناموجود",
                        "zero_default": True,
                    },
                    "url": {
                        "path": "url.uri",
                        "prefix": "https://www.digikala.com",
                    },
                    "image": {
                        "path": [
                            "images.main.url[0]",
                            "images.main.webp_url[0]",
                        ],
                        "strip": True,
                        "default": "",
                    },
                },
                "format": "{title} — {price}",
                "limit": 5,
                "read": True,
                "direct": True,
                "status": "Searching Digikala…",
                "cache_seconds": 180,
                "empty": "No Digikala products matched '{query}'.",
                "suggest": "data.related_search_words",
                "link": "{url}",
                "prefer": {
                    "when_query_has_any": [
                        "s22", "s23", "s24", "s25", "s26", "iphone",
                        "galaxy", "گوشی", "موبایل",
                    ],
                    "demote_if_title_has": [
                        "کاور", "قاب", "محافظ", "گلس", "شارژر", "کابل",
                    ],
                },
                "command": {
                    "aliases": [
                        "search", "find", "look up", "سرچ", "جستجو",
                        "جست و جو", "بنویس", "نویس", "بگرد", "پیدا کن",
                    ],
                    "query": "query",
                },
                "sample": {"query": "هدفون بی سیم"},
            },
        },
    },
    "youtube": {
        "label": "YouTube",
        "aliases": ["youtube", "یوتیوب", "یوتوب", "یو تیوب"],
        "base_url": "https://www.youtube.com/youtubei/v1/",
        "headers": {
            "Accept": "application/json",
            "Content-Type": "application/json",
            "Origin": "https://www.youtube.com",
            "Referer": "https://www.youtube.com/",
        },
        "actions": {
            "search": {
                "tool": "youtube_search",
                "description": (
                    "Search YouTube and return video titles, channels, and "
                    "watch links. Use this for YouTube searches instead of "
                    "driving Chrome; open a returned link only when the user "
                    "asks to play or show it."
                ),
                "method": "POST",
                "path": "search",
                "body": {
                    "context": {
                        "client": {
                            "clientName": "WEB",
                            "clientVersion": "2.20240101.00.00",
                            "hl": "en",
                            "gl": "US",
                        },
                    },
                    "query": "{query}",
                },
                "schema": {
                    "query": {
                        "type": "string",
                        "description": "Video search words, e.g. 'lofi hip hop' "
                                       "or 'آموزش پایتون'.",
                    },
                },
                "required": ["query"],
                "collection_key": "videoRenderer",
                "fields": {
                    "title": {
                        "path": "title.runs[0].text",
                        "strip": True,
                        "max_chars": 140,
                        "default": "YouTube video",
                    },
                    "channel": {
                        "path": "ownerText.runs[0].text",
                        "strip": True,
                        "max_chars": 60,
                        "default": "YouTube",
                    },
                    "duration": {
                        "path": "lengthText.simpleText",
                        "strip": True,
                    },
                    "views": {
                        "path": "viewCountText.simpleText",
                        "strip": True,
                    },
                    "url": {
                        "path": "videoId",
                        "prefix": "https://www.youtube.com/watch?v=",
                    },
                },
                "format": "{title} — {channel}",
                "limit": 5,
                "read": True,
                "direct": True,
                "status": "Searching YouTube…",
                "cache_seconds": 180,
                "empty": "No YouTube videos matched '{query}'.",
                "link": "{url}",
                "command": {
                    "aliases": [
                        "search", "find", "look up", "سرچ", "جستجو",
                        "جست و جو", "بنویس", "نویس", "بگرد", "پیدا کن",
                    ],
                    "query": "query",
                },
                "sample": {"query": "lofi hip hop"},
            },
        },
    },
}


# ---------------------------------------------------------------------------
# recipe loading and validation
# ---------------------------------------------------------------------------
def _merge(base, override):
    for key, value in (override or {}).items():
        if isinstance(value, dict) and isinstance(base.get(key), dict):
            _merge(base[key], value)
        else:
            base[key] = value
    return base


def _safe_tool_name(value):
    name = re.sub(r"[^a-z0-9_]+", "_", str(value or "").lower()).strip("_")
    if not name:
        return ""
    if name[0].isdigit():
        name = "site_" + name
    return name


def _placeholders(value):
    found = []
    if isinstance(value, str):
        found.extend(_PLACEHOLDER.findall(value))
    elif isinstance(value, dict):
        for item in value.values():
            found.extend(_placeholders(item))
    elif isinstance(value, list):
        for item in value:
            found.extend(_placeholders(item))
    return found


def _schema_for(action):
    schema = action.get("schema")
    if isinstance(schema, dict) and schema:
        out = {}
        for name, spec in schema.items():
            if isinstance(spec, str):
                spec = {"type": spec}
            out[str(name)] = dict(spec) if isinstance(spec, dict) else {}
        return out
    names = []
    for value in (action.get("path"), action.get("params"), action.get("body")):
        for name in _placeholders(value):
            if name not in names:
                names.append(name)
    return {name: {"type": "string"} for name in names}


def _normalize_action(site_key, site, name, raw):
    if not isinstance(raw, dict):
        return None
    action = copy.deepcopy(raw)
    action["name"] = name
    action["tool"] = _safe_tool_name(
        action.get("tool") or f"{site_key}_{name}")
    method = str(action.get("method") or "GET").upper()
    if method not in ("GET", "HEAD", "POST", "PUT", "PATCH", "DELETE"):
        return None
    action["method"] = method
    path = action.get("path")
    if path is None:
        path = ""
    action["path"] = str(path)
    base_url = str(action.get("base_url") or site.get("base_url") or "")
    if not re.match(r"^https?://", base_url, re.I):
        return None
    action["base_url"] = base_url
    if "allow_private" not in action:
        action["allow_private"] = bool(site.get("allow_private"))
    action["schema"] = _schema_for(action)
    required = action.get("required")
    if required is None:
        required = [
            key for key, spec in action["schema"].items()
            if not isinstance(spec, dict) or "default" not in spec
        ]
    action["required"] = [str(key) for key in required]
    action.setdefault("read", method in ("GET", "HEAD"))
    action["read"] = bool(action.get("read"))
    action.setdefault("direct", action["read"] and bool(
        action.get("collection") or action.get("collection_key")
        or action.get("format")))
    action["direct"] = bool(action.get("direct"))
    action.setdefault("limit", 5)
    action.setdefault("timeout", site.get("timeout"))
    return action


def _normalize_site(key, raw):
    if not isinstance(raw, dict):
        return None
    site = copy.deepcopy(raw)
    site["key"] = key
    site["label"] = str(site.get("label") or key.replace("_", " ").title())
    base_url = str(site.get("base_url") or "")
    if not re.match(r"^https?://", base_url, re.I):
        return None
    site["base_url"] = base_url
    actions = {}
    raw_actions = site.get("actions")
    if isinstance(raw_actions, dict):
        for name, action in raw_actions.items():
            normalized = _normalize_action(key, site, str(name), action)
            if normalized is not None:
                actions[str(name)] = normalized
    if not actions:
        return None
    site["actions"] = actions
    return site


def reload(path=None, log=None):
    """Load built-ins plus an optional user recipe file."""
    global SITES, TOOL_INDEX
    sites = copy.deepcopy(BUILTIN_SITES)
    target = Path(path) if path else DEFAULT_PATH
    if not target.is_absolute():
        target = BASE / target
    if target.exists():
        try:
            data = json.loads(target.read_text(encoding="utf-8"))
            raw = data.get("sites") if isinstance(data, dict) and "sites" in data \
                else data
            if isinstance(raw, dict):
                _merge(sites, raw)
            elif log:
                log(f"site api: {target.name} must contain an object of sites")
        except Exception as exc:
            if log:
                log(f"site api: ignoring {target.name}: {exc}")

    normalized = {}
    index = {}
    for key, raw in sites.items():
        site = _normalize_site(str(key), raw)
        if site is None:
            if log:
                log(f"site api: skipped invalid site {key!r}")
            continue
        normalized[site["key"]] = site
        for action in site["actions"].values():
            tool = action["tool"]
            if tool in index:
                if log:
                    log(f"site api: duplicate tool {tool!r}; keeping first")
                continue
            index[tool] = (site["key"], action)
    SITES = normalized
    TOOL_INDEX = index
    return normalized


SITES: dict = {}
TOOL_INDEX: dict = {}
reload()


# ---------------------------------------------------------------------------
# tool metadata
# ---------------------------------------------------------------------------
def tool_specs():
    specs = []
    for tool in sorted(TOOL_INDEX):
        site_key, action = TOOL_INDEX[tool]
        site = SITES[site_key]
        props = {}
        for name, spec in action.get("schema", {}).items():
            if not isinstance(spec, dict):
                spec = {"type": "string"}
            allowed = ("type", "description", "enum", "minimum", "maximum",
                       "default")
            props[name] = {key: spec[key] for key in allowed if key in spec}
        specs.append({
            "type": "function",
            "function": {
                "name": tool,
                "description": (
                    f"Fast API skill for {site['label']}. "
                    f"{action.get('description') or ''} "
                    "Prefer this over browser automation when it fits."
                ).strip(),
                "parameters": {
                    "type": "object",
                    "properties": props,
                    "required": list(action.get("required") or []),
                },
            },
            "_risky": bool(action.get("risky")),
            "_read": bool(action.get("read")),
            "_direct": bool(action.get("direct")),
        })
    return specs


def read_tools():
    return {tool for tool, (_, action) in TOOL_INDEX.items()
            if action.get("read")}


def direct_tools():
    return {tool for tool, (_, action) in TOOL_INDEX.items()
            if action.get("direct")}


def risky_tools():
    return {tool for tool, (_, action) in TOOL_INDEX.items()
            if action.get("risky") and not action.get("read")}


def status_for(tool):
    entry = TOOL_INDEX.get(tool)
    if not entry:
        return None
    return entry[1].get("status")


def describe():
    lines = ["Fast API skills (no browser):"]
    for key in sorted(SITES):
        site = SITES[key]
        for action in site["actions"].values():
            params = ", ".join(action.get("schema", {}))
            lines.append(
                f"- {site['label']}: {action['tool']}({params}) — "
                f"{action.get('description') or action['name']}")
    lines.append(f"Custom sites: {DEFAULT_PATH.name} (same JSON shape).")
    return "\n".join(lines)


# ---------------------------------------------------------------------------
# fast command routing
# ---------------------------------------------------------------------------
_COMMAND_DIGITS = str.maketrans(
    "۰۱۲۳۴۵۶۷۸۹٠١٢٣٤٥٦٧٨٩", "01234567890123456789")
_COMMAND_CHARS = str.maketrans({"ي": "ی", "ك": "ک", "ۀ": "ه", "ة": "ه"})
_COMMAND_EDGE = " \t\r\n.,!?;:،؛؟…\"'«»()[]{}<>-"
_COMMAND_FILLERS = {
    "a", "an", "the", "for", "on", "in", "at", "to", "of", "me", "please",
    "search", "find", "look", "up", "from",
    "توی", "تو", "در", "از", "روی", "به", "با", "برای", "من", "لطفا",
    "لطفاً", "را", "رو", "بار", "سایت", "وبسایت", "صفحه", "که", "و",
    "کن", "کنید", "کنم", "بکن", "یک", "یه",
}
_COMMAND_BLOCKERS = {
    "open", "launch", "start", "navigate", "visit", "click", "play", "pause",
    "download", "install", "delete", "remove", "send", "buy", "purchase",
    "باز", "بازش", "بازکن", "برو", "کلیک", "پخش", "دانلود", "نصب", "حذف",
    "بفرست", "بخر", "خرید", "خریدم", "تماشا", "ببین",
}
_QUERY_KEYS = ("query", "q", "search", "term", "text")


def _command_text(text):
    text = str(text or "").translate(_COMMAND_DIGITS).translate(_COMMAND_CHARS)
    text = text.replace("\u200c", " ").replace("\u200d", " ")
    return re.sub(r"\s+", " ", text).strip().lower()


def _command_tokens(text):
    tokens = [_clean_command_token(token)
              for token in _command_text(text).split(" ")]
    return [token for token in tokens if token]


def _clean_command_token(token):
    return str(token or "").strip(_COMMAND_EDGE)


def _phrase_tokens(phrase):
    return _command_tokens(phrase)


def _remove_phrases(tokens, phrases):
    """Remove every occurrence of each phrase; longest phrases first."""
    result = list(tokens)
    matched = False
    ordered = sorted({tuple(phrase) for phrase in phrases if phrase},
                     key=len, reverse=True)
    for phrase in ordered:
        size = len(phrase)
        index = 0
        while index <= len(result) - size:
            if tuple(result[index:index + size]) == phrase:
                del result[index:index + size]
                matched = True
            else:
                index += 1
    return result, matched


def _strip_command_edges(tokens):
    result = list(tokens)
    while result and (not result[0] or result[0] in _COMMAND_FILLERS):
        result.pop(0)
    while result and (not result[-1] or result[-1] in _COMMAND_FILLERS):
        result.pop()
    return result


def _query_argument(action):
    command = action.get("command")
    if not isinstance(command, dict):
        return None
    key = str(command.get("query") or "")
    schema = action.get("schema") or {}
    if key and key in schema:
        return key
    for candidate in _QUERY_KEYS:
        if candidate in schema:
            return candidate
    return None


def match_command(text):
    """Return (tool, args) for an obvious site search, otherwise None.

    This is deliberately conservative: it only considers read-only actions
    that declare a ``command`` block, and it refuses commands that look like
    open/play/buy navigation. The model and the browser remain the fallback.
    """
    command = _command_text(text)
    if not command:
        return None
    for site_key in sorted(SITES):
        site = SITES[site_key]
        site_phrases = []
        for alias in [site_key, site.get("label")] + list(
                site.get("aliases") or []):
            phrases = _phrase_tokens(alias)
            if phrases:
                site_phrases.append(phrases)
        if not site_phrases:
            continue
        for action in site["actions"].values():
            if not action.get("read") or not action.get("direct"):
                continue
            if action.get("risky"):
                continue
            query_key = _query_argument(action)
            if not query_key:
                continue
            required = [str(key) for key in action.get("required") or []]
            if any(key != query_key for key in required):
                continue
            command_cfg = action.get("command") or {}
            action_phrases = [_phrase_tokens(alias) for alias in
                              command_cfg.get("aliases") or []]
            action_phrases = [phrase for phrase in action_phrases if phrase]

            tokens = _command_tokens(command)
            first_site = None
            for phrase in sorted(site_phrases, key=len, reverse=True):
                for index in range(0, len(tokens) - len(phrase) + 1):
                    if tokens[index:index + len(phrase)] == phrase:
                        first_site = index if first_site is None else min(
                            first_site, index)
            if first_site is None:
                continue
            tokens, found_action = _remove_phrases(tokens, action_phrases)
            tokens, _ = _remove_phrases(tokens, site_phrases)
            if not found_action and first_site > 0:
                continue
            tokens = _strip_command_edges(tokens)
            if not tokens:
                continue
            if any(token in _COMMAND_BLOCKERS for token in tokens):
                continue
            query = " ".join(tokens)
            if len(query) < 2 or len(query) > 120:
                continue
            if not re.search(r"[0-9a-z\u0600-\u06ff]", query):
                continue
            return action["tool"], {query_key: query}
    return None


# ---------------------------------------------------------------------------
# HTTP and extraction helpers
# ---------------------------------------------------------------------------
class ApiError(RuntimeError):
    pass


def _fill(value, values, quote=False):
    if isinstance(value, str):
        def replace(match):
            key = match.group(1)
            if key not in values or values[key] is None:
                return match.group(0)
            text = str(values[key])
            return urllib.parse.quote(text, safe="") if quote else text
        return _PLACEHOLDER.sub(replace, value)
    if isinstance(value, dict):
        return {key: _fill(item, values, quote=quote)
                for key, item in value.items()}
    if isinstance(value, list):
        return [_fill(item, values, quote=quote) for item in value]
    return value


def _resolve(node, path):
    if not isinstance(path, str) or not path:
        return node
    current = node
    for token in re.findall(r"[^.\[\]]+|\[\d+\]", path):
        if token.startswith("["):
            try:
                index = int(token[1:-1])
            except Exception:
                return None
            if not isinstance(current, (list, tuple)) or index >= len(current):
                return None
            current = current[index]
        else:
            if not isinstance(current, dict):
                return None
            current = current.get(token)
        if current is None:
            return None
    return current


def _resolve_any(node, paths):
    if isinstance(paths, str):
        paths = [paths]
    for path in paths or []:
        value = _resolve(node, path)
        if value is not None and value != "":
            return value
    return None


def _field(item, spec):
    if isinstance(spec, str):
        spec = {"path": spec}
    if not isinstance(spec, dict):
        return ""
    raw = _resolve_any(item, spec.get("path"))
    if raw is not None and spec.get("zero_default"):
        try:
            if float(raw) == 0:
                raw = None
        except Exception:
            pass
    if raw is None or raw == "":
        default = spec.get("default", "")
        return str(default) if default is not None else ""
    if spec.get("first") and isinstance(raw, (list, tuple)):
        raw = raw[0] if raw else None
    if isinstance(raw, (list, tuple)):
        raw = str(spec.get("join", " ")).join(str(x) for x in raw)
    if spec.get("strip_html"):
        raw = re.sub(r"<[^>]+>", " ", str(raw))
        raw = html.unescape(raw)
    if spec.get("strip", True):
        raw = " ".join(str(raw).split())
    if spec.get("div") is not None:
        try:
            raw = float(raw) / float(spec["div"])
        except Exception:
            pass
    if spec.get("round") is not None:
        try:
            raw = round(float(raw), int(spec["round"]))
        except Exception:
            pass
    if spec.get("comma"):
        try:
            raw = f"{int(round(float(raw))):,}"
        except Exception:
            pass
    text = str(raw)
    if spec.get("max_chars"):
        try:
            text = text[:int(spec["max_chars"])]
        except Exception:
            pass
    return (str(spec.get("prefix") or "") + text
            + str(spec.get("suffix") or ""))


def _find_key(node, key, limit):
    found = []
    stack = [node]
    while stack and len(found) < limit:
        current = stack.pop()
        if isinstance(current, dict):
            if key in current and isinstance(current[key], dict):
                found.append(current[key])
                continue
            stack.extend(reversed(list(current.values())))
        elif isinstance(current, list):
            stack.extend(reversed(current))
    return found


def _collection(data, action, limit):
    key = action.get("collection_key")
    if key:
        return _find_key(data, str(key), limit)
    path = action.get("collection")
    found = _resolve(data, path) if path else data
    if found is None:
        return []
    if isinstance(found, dict):
        return [found]
    if isinstance(found, list):
        return found
    return []


def _query_text(values):
    for key in ("query", "q", "search", "term", "text"):
        if values.get(key):
            return str(values[key])
    return ""


def _suggestions(data, action):
    path = action.get("suggest")
    if not path:
        return []
    value = _resolve(data, path)
    if not isinstance(value, list):
        return []
    out = []
    for item in value:
        if isinstance(item, dict):
            item = item.get("keyword") or item.get("title") or item.get("text")
        text = " ".join(str(item or "").split())
        if text and text not in out:
            out.append(text)
        if len(out) >= 5:
            break
    return out


def _clean_line(line):
    line = " ".join(str(line or "").split())
    line = re.sub(r"\s*\(\s*\)", "", line)
    line = re.sub(r"\s*—\s*—\s*", " — ", line)
    line = re.sub(r"\s*—\s*—\s*", " — ", line)
    return line.strip(" —-|")


def _rows_for(action, data, values, limit):
    items = _collection(data, action, limit * 4)
    rows = []
    for item in items:
        if not isinstance(item, dict):
            continue
        fields = {
            name: _field(item, spec)
            for name, spec in (action.get("fields") or {}).items()
        }
        template = action.get("format")
        if template:
            line = str(template).format_map(_SafeDict(fields))
        else:
            line = " — ".join(value for value in fields.values() if value)
        line = _clean_line(line)
        if not line:
            continue
        rows.append((line, fields))

    prefer = action.get("prefer") or {}
    query = _query_text(values).lower()
    if rows and prefer:
        watch = [str(x).lower() for x in
                 prefer.get("when_query_has_any") or []]
        if not watch or any(word in query for word in watch):
            drops = [str(x).lower() for x in
                     prefer.get("demote_if_title_has") or []]
            rows.sort(key=lambda row: any(
                word in row[0].lower() for word in drops))
    return rows[:limit]


def _format_result(site_key, site, action, data, values, cfg):
    limit = action.get("limit") or cfg.get("max_results", 5)
    try:
        limit = max(1, min(10, int(limit)))
    except Exception:
        limit = 5
    rows = _rows_for(action, data, values, limit)
    query = _query_text(values).lower()
    label = site["label"]
    if not rows:
        empty = action.get("empty") or f"{label}: no results for {{query}}."
        text = str(empty).format_map(_SafeDict(values))
        suggestions = _suggestions(data, action)
        if suggestions:
            text += "\nTry: " + ", ".join(suggestions)
        return text

    count = _resolve(data, action.get("count_path")) \
        if action.get("count_path") else None
    heading = f"{label} — {len(rows)}"
    if count not in (None, ""):
        heading += f" of {count}"
    heading += " result" if len(rows) == 1 else " results"
    if query:
        heading += f" for \"{_query_text(values)}\""
    lines = [heading + ":"]
    numbered = action.get("numbered", True)
    for index, (line, _fields) in enumerate(rows, 1):
        lines.append(f"{index}. {line}" if numbered else line)
    link_template = action.get("link")
    if link_template:
        link = str(link_template).format_map(_SafeDict(rows[0][1])).strip()
        if link:
            lines.append(f"Top link: {link}")
    hint = action.get("hint")
    if hint:
        lines.append(str(hint))
    text = "\n".join(lines)
    max_chars = int(cfg.get("max_chars", 3000))
    if max_chars > 0 and len(text) > max_chars:
        text = text[:max_chars].rstrip() + "…"
    return text


class _SafeDict(dict):
    def __missing__(self, key):
        return ""


def _ssl_context(cfg):
    if cfg.get("insecure_ssl"):
        return ssl._create_unverified_context()
    if certifi is not None:
        try:
            return ssl.create_default_context(cafile=certifi.where())
        except Exception:
            pass
    return ssl.create_default_context()


class _SafeRedirectHandler(urllib.request.HTTPRedirectHandler):
    """Keep redirects from escaping the public-URL safety check."""

    def __init__(self, allow_private=False):
        self.allow_private = bool(allow_private)

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        try:
            _safe_url(newurl, {"allow_private": self.allow_private})
        except ApiError as exc:
            raise urllib.error.URLError(str(exc)) from exc
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def _opener(site_key, cfg, allow_private=False):
    proxy = str(cfg.get("proxy") or "").strip()
    key = (site_key, proxy.lower(), bool(cfg.get("insecure_ssl")),
           bool(allow_private))
    opener = _OPENERS.get(key)
    if opener is not None:
        return opener
    handlers = [
        _SafeRedirectHandler(allow_private),
        urllib.request.HTTPCookieProcessor(http.cookiejar.CookieJar()),
        urllib.request.HTTPSHandler(context=_ssl_context(cfg)),
    ]
    if proxy.lower() == "direct":
        handlers.append(urllib.request.ProxyHandler({}))
    elif proxy:
        if "://" not in proxy:
            proxy = "http://" + proxy
        handlers.append(urllib.request.ProxyHandler(
            {"http": proxy, "https": proxy}))
    opener = urllib.request.build_opener(*handlers)
    _OPENERS[key] = opener
    return opener


def _safe_url(url, action=None):
    try:
        parsed = urllib.parse.urlparse(url)
    except Exception as exc:
        raise ApiError(f"invalid URL: {exc}") from exc
    if parsed.scheme not in ("http", "https") or not parsed.hostname:
        raise ApiError("only http(s) URLs are supported")
    allow_private = bool((action or {}).get("allow_private"))
    host = parsed.hostname.lower().rstrip(".")
    if allow_private:
        return url
    if host in _PRIVATE_HOSTS or host.endswith(".local"):
        raise ApiError(f"refusing a private host: {host}")
    try:
        address = ipaddress.ip_address(host)
    except ValueError:
        address = None
    if address is not None and (
            address.is_private or address.is_loopback or address.is_link_local
            or address.is_reserved or address.is_unspecified):
        raise ApiError(f"refusing a private address: {host}")
    if address is None and "." not in host:
        raise ApiError(f"refusing a single-label host: {host}")
    return url


def _coerce_args(action, args):
    schema = action.get("schema") or {}
    values = {}
    for key, spec in schema.items():
        if not isinstance(spec, dict):
            spec = {"type": "string"}
        value = args.get(key, spec.get("default"))
        if value is None:
            continue
        kind = str(spec.get("type") or "string").lower()
        try:
            if kind == "integer":
                value = int(float(value))
            elif kind == "number":
                value = float(value)
            elif kind == "boolean":
                if isinstance(value, str):
                    value = value.strip().lower() not in ("false", "0", "no", "")
                else:
                    value = bool(value)
            elif kind == "string":
                value = str(value)
        except Exception:
            raise ApiError(f"argument {key!r} must be {kind}")
        if "minimum" in spec and value < spec["minimum"]:
            value = spec["minimum"]
        if "maximum" in spec and value > spec["maximum"]:
            value = spec["maximum"]
        if spec.get("enum") and value not in spec["enum"]:
            raise ApiError(f"argument {key!r} must be one of "
                           f"{', '.join(map(str, spec['enum']))}")
        if value == "":
            continue
        values[key] = value
    for key in action.get("required") or []:
        if values.get(key) in (None, ""):
            raise ApiError(f"missing required argument {key!r}")
    return values


def _cache_get(key):
    now = time.time()
    with _CACHE_LOCK:
        entry = _CACHE.get(key)
        if not entry:
            return None
        expires, data = entry
        if expires < now:
            _CACHE.pop(key, None)
            return None
        return data


def _cache_put(key, data, seconds):
    if seconds <= 0:
        return
    now = time.time()
    with _CACHE_LOCK:
        expired = [k for k, (exp, _) in _CACHE.items() if exp < now]
        for k in expired:
            _CACHE.pop(k, None)
        while len(_CACHE) >= CACHE_LIMIT:
            _CACHE.pop(next(iter(_CACHE)))
        _CACHE[key] = (now + seconds, data)


def _call(site_key, site, action, values, cfg, log):
    label = site["label"]
    method = action["method"]
    base = action["base_url"]
    path = _fill(action.get("path") or "", values, quote=True)
    if path.startswith("http://") or path.startswith("https://"):
        url = path
    else:
        url = base.rstrip("/") + "/" + path.lstrip("/")
    _safe_url(url, action)

    params = {}
    for key, template in (action.get("params") or {}).items():
        value = _fill(template, values)
        if value is None:
            continue
        text = str(value)
        if text == "" and "{" in str(template):
            continue
        params[key] = text
    body = _fill(action.get("body"), values)
    headers = {"User-Agent": cfg.get("user_agent") or DEFAULT_UA}
    headers.update(site.get("headers") or {})
    headers.update(action.get("headers") or {})

    auth = action.get("auth") or site.get("auth")
    use_cache = bool(action.get("cache", True))
    if auth:
        env = str(auth.get("env") or "")
        token = os.environ.get(env, "") if env else ""
        if not token:
            raise ApiError(f"{label}: set {env or 'the auth variable'} first")
        if auth.get("param"):
            params[str(auth["param"])] = token
            use_cache = False
        else:
            header = str(auth.get("header") or "Authorization")
            headers[header] = str(auth.get("prefix") or "") + token
            use_cache = False
    header_env = {}
    header_env.update(site.get("header_env") or {})
    header_env.update(action.get("header_env") or {})
    for header, env in header_env.items():
        token = os.environ.get(str(env), "")
        if not token:
            raise ApiError(f"{label}: set {env} first")
        headers[str(header)] = token
        use_cache = False

    if method in ("GET", "HEAD"):
        if params:
            url += ("&" if "?" in url else "?") + urllib.parse.urlencode(params)
    data = None
    if method not in ("GET", "HEAD"):
        data = json.dumps(body if body is not None else {}).encode("utf-8")

    timeout = action.get("timeout") or cfg.get("timeout", 20)
    try:
        timeout = max(3.0, min(90.0, float(timeout)))
    except Exception:
        timeout = 20.0
    cache_key = None
    if use_cache and method in ("GET", "HEAD"):
        raw_key = f"{site_key}|{method}|{url}"
        cache_key = hashlib.sha256(raw_key.encode("utf-8")).hexdigest()
        cached = _cache_get(cache_key)
        if cached is not None:
            log(f"api: {site_key}.{action['name']} cache hit")
            return cached

    request = urllib.request.Request(url, data=data, headers=headers,
                                     method=method)
    started = time.monotonic()
    try:
        response = _opener(
            site_key, cfg, bool(action.get("allow_private"))
        ).open(request, timeout=timeout)
        status = getattr(response, "status", 200)
        raw = response.read(MAX_BODY + 1)
    except urllib.error.HTTPError as exc:
        detail = ""
        try:
            detail = exc.read(300).decode("utf-8", "replace")
        except Exception:
            pass
        detail = " ".join(detail.split())[:160]
        raise ApiError(f"{label}: HTTP {exc.code}" +
                       (f" — {detail}" if detail else "")) from exc
    except urllib.error.URLError as exc:
        reason = getattr(exc, "reason", exc)
        raise ApiError(f"{label}: cannot reach the API — {reason}") from exc
    except Exception as exc:
        raise ApiError(f"{label}: request failed — {exc}") from exc
    elapsed = (time.monotonic() - started) * 1000
    if len(raw) > MAX_BODY:
        raise ApiError(f"{label}: the response was too large")
    if status >= 400:
        raise ApiError(f"{label}: HTTP {status}")
    try:
        data = json.loads(raw.decode("utf-8", "replace"))
    except Exception as exc:
        raise ApiError(f"{label}: the API did not return JSON") from exc
    if isinstance(data, dict):
        api_status = data.get("status")
        if api_status not in (None, 0, 200, "200") and not data.get("data"):
            message = data.get("error_msg") or data.get("message") or api_status
            raise ApiError(f"{label}: {message}")
    log(f"api: {site_key}.{action['name']} {status} "
        f"{elapsed:.0f}ms {len(raw)}B")
    if cache_key:
        seconds = action.get("cache_seconds", cfg.get("cache_seconds", 60))
        try:
            _cache_put(cache_key, data, float(seconds))
        except Exception:
            pass
    return data


def _confirm(ctx, title, detail):
    if not getattr(ctx, "confirm", None):
        return False
    try:
        return bool(ctx.confirm(title, detail))
    except Exception as exc:
        log = getattr(ctx, "log", None)
        if log:
            log(f"site api: confirm failed: {exc}")
        return False


def fetch_bytes(url, cfg=None, headers=None, timeout=None, max_bytes=None,
                log=None):
    """Download a public image/file with the same TLS and safety rules."""
    cfg = cfg or {}
    _safe_url(url)
    request_headers = {
        "User-Agent": cfg.get("user_agent") or DEFAULT_UA,
        "Accept": "image/avif,image/webp,image/*,*/*;q=0.8",
    }
    request_headers.update(headers or {})
    seconds = timeout if timeout is not None else cfg.get("timeout", 20)
    try:
        seconds = max(3.0, min(60.0, float(seconds)))
    except Exception:
        seconds = 20.0
    cap = int(max_bytes or 6 * 1024 * 1024)
    request = urllib.request.Request(url, headers=request_headers)
    try:
        response = _opener("media", cfg).open(request, timeout=seconds)
        status = getattr(response, "status", 200)
        raw = response.read(cap + 1)
    except urllib.error.HTTPError as exc:
        raise ApiError(f"image download failed: HTTP {exc.code}") from exc
    except urllib.error.URLError as exc:
        reason = getattr(exc, "reason", exc)
        raise ApiError(f"image download failed: {reason}") from exc
    except Exception as exc:
        raise ApiError(f"image download failed: {exc}") from exc
    if status >= 400:
        raise ApiError(f"image download failed: HTTP {status}")
    if len(raw) > cap:
        raise ApiError("image is too large")
    content_type = "image/jpeg"
    try:
        content_type = response.headers.get_content_type() or content_type
    except Exception:
        pass
    if log:
        log(f"image: {status} {len(raw)}B {content_type}")
    return raw, content_type


def fetch_data(tool, args, ctx):
    """Fetch raw JSON for a read-only action (used by gallery builders)."""
    entry = TOOL_INDEX.get(tool)
    if not entry:
        raise ApiError(f"unknown API skill {tool!r}")
    site_key, action = entry
    site = SITES[site_key]
    cfg = ((getattr(ctx, "config", None) or {}).get("site_api") or {})
    if not cfg.get("enabled", True):
        raise ApiError("API skills are disabled in config")
    if not action.get("read"):
        raise ApiError(f"{tool} is not a read action")
    values = _coerce_args(action, args if isinstance(args, dict) else {})
    log = getattr(ctx, "log", None) or (lambda *_: None)
    data = _call(site_key, site, action, values, cfg, log)
    return site, action, values, data


def fetch_rows(tool, args, ctx, limit=None):
    """Fetch a read action and return its extracted result rows."""
    site, action, values, data = fetch_data(tool, args, ctx)
    if limit is None:
        limit = action.get("limit") or 5
    try:
        limit = max(1, min(20, int(limit)))
    except Exception:
        limit = 5
    rows = _rows_for(action, data, values, limit)
    return site, action, values, data, rows


def execute_tool(tool, args, ctx):
    entry = TOOL_INDEX.get(tool)
    if not entry:
        return f"ERROR: unknown API skill {tool!r}."
    site_key, action = entry
    site = SITES[site_key]
    cfg = ((getattr(ctx, "config", None) or {}).get("site_api") or {})
    if not cfg.get("enabled", True):
        return "ERROR: API skills are disabled in config."
    try:
        values = _coerce_args(action, args if isinstance(args, dict) else {})
    except ApiError as exc:
        return f"ERROR: {exc}"
    if action.get("risky") and not action.get("read"):
        label = action.get("description") or tool
        if not _confirm(ctx, "Run this site action?",
                        f"{site['label']}: {label}"):
            return "The user declined that site action."
    log = getattr(ctx, "log", None) or (lambda *_: None)
    try:
        data = _call(site_key, site, action, values, cfg, log)
    except ApiError as exc:
        return f"ERROR: {exc}"
    return _format_result(site_key, site, action, data, values, cfg)


# ---------------------------------------------------------------------------
# health check
# ---------------------------------------------------------------------------
class _CheckContext:
    def __init__(self, config, log):
        self.config = config
        self.log = log

    def confirm(self, title, detail):
        return False


def check(config, log=print):
    ok = True
    ctx = _CheckContext(config, log)
    for tool in sorted(TOOL_INDEX):
        site_key, action = TOOL_INDEX[tool]
        sample = action.get("sample")
        if not isinstance(sample, dict):
            continue
        log(f"checking {tool} ...")
        result = execute_tool(tool, sample, ctx)
        if result.startswith("ERROR:"):
            log("  " + result)
            ok = False
        else:
            first = result.splitlines()[0] if result else ""
            log(f"  {first}")
            log(f"  ({len(result)} chars)")
    return ok
