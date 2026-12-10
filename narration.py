#!/usr/bin/env python3
"""Short, in-character spoken lines for Seda's actions and results.

These are deliberately template-based: a spoken update should feel immediate
and human, not wait for another model call. Every line stays short enough to
finish while the real action is still running.
"""

from __future__ import annotations

import random
import re
from urllib.parse import urlparse

from tts import is_rtl

SITE_NAMES = {
    "digikala": "Digikala",
    "youtube": "YouTube",
    "google": "Google",
    "github": "GitHub",
    "wikipedia": "Wikipedia",
    "stackoverflow": "Stack Overflow",
    "duckduckgo": "DuckDuckGo",
    "bing": "Bing",
    "amazon": "Amazon",
    "instagram": "Instagram",
    "telegram": "Telegram",
    "twitter": "X",
    "x": "X",
}

OPEN_RE = re.compile(
    r"\b(open|launch|go to|take me to|bring up|pull up)\b|"
    r"(باز کن|بازش کن|برو به|اجرا کن)", re.I)
INFO_RE = re.compile(
    r"\b(what|why|how|price|cost|tell me|read|summar|find|search|"
    r"compare|explain|check)\b|"
    r"(چی|چرا|چطور|چگونه|قیمت|بگو|بخوان|خلاصه|توضیح|پیدا|جستجو|سرچ)", re.I)


def is_open_command(text):
    """True for a request to open something, not a request to read it."""
    text = str(text or "")
    return bool(OPEN_RE.search(text)) and not INFO_RE.search(text)


def _address(tts_cfg, rtl):
    value = str((tts_cfg or {}).get("address_as", "") or "").strip()
    if not value:
        return ""
    if rtl and value.lower() == "sir":
        return "قربان"
    return value


def _suffix(address, rtl):
    if not address:
        return ""
    return ("، " if rtl else ", ") + address


SIR_START_RE = re.compile(
    r"(?i)(^|(?<=[.!?])\s+)(?:sir|madam)\s*[,،]\s*")
SIR_TAIL_RE = re.compile(r"(?i)\s*[,،]\s*(?:sir|madam)\b")
FA_SIR_START_RE = re.compile(r"(^|(?<=[.!?])\s+)قربان\s*[،,]\s*")
FA_SIR_TAIL_RE = re.compile(r"\s*[،,]\s*قربان\b")


def strip_address(text):
    """Remove a stray 'sir' from a model or learned answer.

    The prompt keeps the tone friendly, but old learned answers can still
    contain the old honorific. Only comma-led forms are touched, so titles
    such as "Sir Isaac Newton" survive.
    """
    text = str(text or "")
    text = SIR_START_RE.sub(r"\1", text)
    text = SIR_TAIL_RE.sub("", text)
    text = FA_SIR_START_RE.sub(r"\1", text)
    text = FA_SIR_TAIL_RE.sub("", text)
    return re.sub(r"[ \t]{2,}", " ", text).strip()


def _clean_query(value, limit=70):
    text = re.sub(r"\s+", " ", str(value or "")).strip()
    text = text.strip(" \t\"'“”‘’.,،;؛:!?؟")
    if len(text) > limit:
        text = text[:limit].rsplit(" ", 1)[0].rstrip(".,،;؛") + "…"
    return text


def site_name(url):
    raw = str(url or "").strip()
    if not raw:
        return ""
    if "://" not in raw:
        raw = "https://" + raw
    try:
        host = (urlparse(raw).hostname or "").lower()
    except ValueError:
        return ""
    host = host.removeprefix("www.")
    label = host.split(".")[0]
    if not label:
        return ""
    if label in SITE_NAMES:
        return SITE_NAMES[label]
    return label.replace("-", " ").replace("_", " ").title()


def ack(tts_cfg, rtl=False, rng=None):
    suffix = _suffix(_address(tts_cfg, rtl), rtl)
    if rtl:
        lines = [f"در خدمتم{suffix}.", f"الان انجامش می‌دهم{suffix}.",
                 f"حواسم هست{suffix}."]
    else:
        lines = [f"I'm on it{suffix}.", f"Right away{suffix}.",
                 f"Got it{suffix}."]
    return (rng or random).choice(lines)


def action(name, args, tts_cfg, rtl=False):
    """A short line for the first meaningful step of a request."""
    name = str(name or "")
    args = args if isinstance(args, dict) else {}
    suffix = _suffix(_address(tts_cfg, rtl), rtl)
    query = _clean_query(args.get("query") or args.get("q") or "")
    if query and not rtl and is_rtl(query):
        query = ""

    if name == "digikala_search":
        if query:
            return (f"دارم در دیجی‌کالا دنبال {query} می‌گردم{suffix}."
                    if rtl else f"I'm searching Digikala for {query}{suffix}.")
        return (f"دارم در دیجی‌کالا می‌گردم{suffix}."
                if rtl else f"I'm searching Digikala{suffix}.")
    if name == "youtube_search":
        if query:
            return (f"دارم در یوتیوب دنبال {query} می‌گردم{suffix}."
                    if rtl else f"I'm searching YouTube for {query}{suffix}.")
        return (f"دارم در یوتیوب می‌گردم{suffix}."
                if rtl else f"I'm searching YouTube{suffix}.")
    if name == "web_search":
        if query:
            return (f"دارم دنبال {query} می‌گردم{suffix}."
                    if rtl else f"I'm searching the web for {query}{suffix}.")
        return (f"دارم در وب می‌گردم{suffix}."
                if rtl else f"I'm searching the web{suffix}.")
    if name == "browser_navigate":
        site = site_name(args.get("url"))
        if site:
            return (f"دارم {site} را باز می‌کنم{suffix}."
                    if rtl else f"Opening {site}{suffix}.")
        return (f"دارم صفحه را باز می‌کنم{suffix}."
                if rtl else f"Opening the page{suffix}.")
    if name == "open_app":
        app = _clean_query(args.get("name") or args.get("app"), 40)
        if app:
            return (f"دارم {app} را باز می‌کنم{suffix}."
                    if rtl else f"Opening {app}{suffix}.")
        return (f"دارم بازش می‌کنم{suffix}."
                if rtl else f"Opening it{suffix}.")
    if name in ("open_url", "open_path"):
        return (f"دارم بازش می‌کنم{suffix}."
                if rtl else f"Opening it{suffix}.")
    if name == "digikala_pictures":
        return (f"دارم عکس‌ها را می‌آورم{suffix}."
                if rtl else f"Getting the pictures{suffix}.")
    if name == "browser_type":
        return (f"دارم تایپ می‌کنم{suffix}."
                if rtl else f"Typing it in{suffix}.")
    if name == "browser_click":
        return (f"دارم کلیک می‌کنم{suffix}."
                if rtl else f"Clicking it{suffix}.")
    if name == "browser_snapshot":
        return (f"دارم صفحه را می‌خوانم{suffix}."
                if rtl else f"Reading the page{suffix}.")
    if name == "write_file":
        return (f"دارم فایل را می‌نویسم{suffix}."
                if rtl else f"Writing that file{suffix}.")
    if name == "run_shell":
        return (f"دارم دستور را اجرا می‌کنم{suffix}."
                if rtl else f"Running that command{suffix}.")
    if name == "set_timer":
        return (f"دارم تایمر را تنظیم می‌کنم{suffix}."
                if rtl else f"Setting the timer{suffix}.")
    if name in ("read_file", "list_dir"):
        return (f"دارم نگاه می‌کنم{suffix}."
                if rtl else f"Checking that{suffix}.")
    return ""


def hint(name, result=""):
    """Choose the spoken completion style for a successful action."""
    text = str(result or "").strip()
    if text.startswith("ERROR:"):
        return "error"
    if re.match(r"^no\b.*\b(matched|found)\b", text, re.I):
        return ""
    name = str(name or "")
    if name == "digikala_search":
        return "price"
    if name == "digikala_pictures":
        return "pictures"
    if name in ("browser_navigate", "open_app", "open_url", "open_path"):
        return "page"
    if name in ("youtube_search", "web_search"):
        return "search"
    if name == "run_shell":
        return "shell"
    if name in ("write_file", "insert_text"):
        return "write"
    if name == "media":
        return "media"
    return ""


def completion(kind, tts_cfg, rtl=False):
    suffix = _suffix(_address(tts_cfg, rtl), rtl)
    if kind == "price":
        return (f"قیمت این است{suffix}. جزئیات روی صفحه است." if rtl
                else f"Here's the price{suffix}. The details are on the "
                     "screen.")
    if kind == "page":
        return (f"باز شد و آماده است{suffix}." if rtl
                else f"It's open and ready on your PC{suffix}.")
    if kind == "pictures":
        return (f"عکس‌ها آماده‌اند{suffix}." if rtl
                else f"The pictures are ready{suffix}.")
    if kind == "search":
        return (f"این چیزهایی است که پیدا کردم{suffix}. روی صفحه است." if rtl
                else f"Here's what I found{suffix}. It's on the screen.")
    if kind == "shell":
        return (f"انجام شد{suffix}. خروجی روی صفحه است." if rtl
                else f"Done{suffix}. The output is on the screen.")
    if kind == "write":
        return f"ذخیره شد{suffix}." if rtl else f"Saved{suffix}."
    if kind == "media":
        return f"انجام شد{suffix}." if rtl else f"Done{suffix}."
    if kind == "error":
        return (f"این یکی جواب نداد{suffix}. جزئیات روی صفحه است." if rtl
                else f"That didn't work{suffix}. The details are on the "
                     "screen.")
    if kind == "done":
        return (f"انجام شد{suffix}. نتیجه روی صفحه است." if rtl
                else f"Done{suffix}. The result is on the screen.")
    return ""
