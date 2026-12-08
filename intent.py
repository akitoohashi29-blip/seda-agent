#!/usr/bin/env python3
"""Wake-word handling and fast, offline intent parsing.

Only utterances that start with a configured wake word are treated as agent
commands; everything else remains ordinary dictation. The local parser covers
the common, unambiguous commands so they work without any model or network.
"""

from __future__ import annotations

import difflib
import re
from dataclasses import dataclass, field
from urllib.parse import quote

FA_DIGITS = str.maketrans("۰۱۲۳۴۵۶۷۸۹٠١٢٣٤٥٦٧٨٩", "01234567890123456789")
FA_CHARS = str.maketrans({"ي": "ی", "ك": "ک", "ۀ": "ه", "ة": "ه"})
EDGE_PUNCT = " \t\r\n.,!?;:،؛؟…\"'«»()[]{}<>"
DIACRITICS = re.compile("[\u064b-\u065f\u0670\u200c\u200d]")

# Small speech recognizers routinely spell a name differently. These families
# let "Siri", "Siri's", "siry", "seri" and "سیری" all start a command without
# requiring the user to edit the wake-word list.
WAKE_FAMILIES = (
    {"siri", "siry", "sirri", "sirry", "siree", "seree", "seery",
     "seri", "sery", "sirii", "sir", "sira", "sire", "sari", "sary",
     "sirree", "saddle",
     # Compatibility aliases: tinyasr sometimes transcribes "Siri" as the
     # old name, and long-time users still say it out of habit.
     "seda", "sedda", "sada", "sadda",
     "سیری", "صیری", "سیرى", "صدا", "سدا", "صدی", "سیدا"},
)
WAKE_FILLERS = {
    "hey", "hi", "hello", "ok", "okay", "yo", "هی", "سلام", "اوکی",
}


def normalize(text):
    """Normalize Persian variants and digits, collapse whitespace."""
    text = (text or "").translate(FA_DIGITS).translate(FA_CHARS)
    text = DIACRITICS.sub("", text)
    text = re.sub(r"\s+", " ", text).strip()
    return text


def _clean_token(token):
    return token.strip(EDGE_PUNCT).lower()


def _wake_token(token):
    token = _clean_token(token)
    return re.sub(r"['’]s$", "", token)


def _same_wake(got, expected):
    got = _wake_token(got)
    expected = _wake_token(expected)
    if not got or not expected:
        return False
    if got == expected:
        return True
    for family in WAKE_FAMILIES:
        if got in family and expected in family:
            return True
    # One-character spelling slips are tolerated for longer Latin spellings.
    # Persian stays exact (plus the family above) so ordinary words such as
    # "سیر" are not mistaken for the wake word.
    if (len(got) >= 4 and len(expected) >= 4 and got[0] == expected[0]
            and got.isascii() and expected.isascii()):
        return difflib.SequenceMatcher(None, got, expected).ratio() >= 0.84
    return False


def strip_wake(text, wake_words):
    """Return (is_command, remainder) if text starts with a wake word."""
    text = normalize(text)
    if not text:
        return False, ""
    if isinstance(wake_words, str):
        wake_words = [wake_words]
    tokens = text.split(" ")
    candidates = []
    for word in wake_words or []:
        parts = [_wake_token(part) for part in normalize(word).split()]
        if parts and all(parts):
            candidates.append(parts)
    candidates.sort(key=len, reverse=True)

    def remainder(start):
        rest_tokens = tokens[start:]
        while rest_tokens and not _clean_token(rest_tokens[0]):
            rest_tokens.pop(0)
        return True, " ".join(rest_tokens).strip()

    for parts in candidates:
        if len(tokens) < len(parts):
            continue
        if all(_same_wake(tokens[i], parts[i]) for i in range(len(parts))):
            return remainder(len(parts))

    # "Hey Siri" and "OK Siri" work even when only "siri" is configured.
    if len(tokens) >= 2 and _wake_token(tokens[0]) in WAKE_FILLERS:
        for parts in candidates:
            if len(parts) == 1 and _same_wake(tokens[1], parts[0]):
                return remainder(2)
    return False, ""


def is_url_like(value):
    value = (value or "").strip()
    if re.match(r"^(https?://|www\.)\S+$", value, re.I):
        return True
    return bool(re.match(r"^[\w-]+(?:\.[\w-]+)+(?:/[^\s]*)?$", value)) and \
        not value.lower().endswith((".exe", ".lnk", ".bat", ".cmd")) and \
        not FILE_EXT.search(value)


FILE_EXT = re.compile(
    r"\.(?:txt|md|markdown|pdf|docx?|xlsx?|pptx?|csv|json|log|py|js|ts|"
    r"html?|css|png|jpe?g|gif|webp|mp3|wav|mp4|zip|7z|rar|exe|lnk|bat|"
    r"cmd|ps1)$", re.I)


def looks_like_path(value):
    """True for something that is clearly a file path, not an app name."""
    value = (value or "").strip().strip("\"'")
    if not value:
        return False
    return bool(re.search(r"[\\/]", value) or re.match(r"^[A-Za-z]:", value)
                or FILE_EXT.search(value))


def clean_target(value):
    """Drop articles and suffixes that speech recognizers like to add."""
    value = (value or "").strip().strip("\"'")
    value = re.sub(r"^(?:the|a|an)\s+", "", value, flags=re.I)
    value = re.sub(r"\s+(?:app|application|program)$", "", value, flags=re.I)
    value = re.sub(r"^(?:برنامه|اپ)\s+", "", value)
    return value.strip()


@dataclass
class LocalIntent:
    tool: str
    args: dict = field(default_factory=dict)
    note: str = ""


UNITS = {
    "s": 1, "sec": 1, "secs": 1, "second": 1, "seconds": 1,
    "m": 60, "min": 60, "mins": 60, "minute": 60, "minutes": 60,
    "h": 3600, "hr": 3600, "hrs": 3600, "hour": 3600, "hours": 3600,
    "ثانیه": 1, "دقیقه": 60, "ساعت": 3600,
}

TIMER_EN = re.compile(
    r"^(?:set\s+(?:a\s+)?timer\s+for|set\s+timer|timer)\s+"
    r"(\d+(?:\.\d+)?)\s*(seconds?|secs?|s|minutes?|mins?|m|hours?|hrs?|h)\b",
    re.I)
TIMER_FA = re.compile(
    r"^(?:یه\s+)?تایمر\s+(\d+(?:\.\d+)?)\s*(ثانیه|دقیقه|ساعت)")
TIMER_FA2 = re.compile(
    r"^(\d+(?:\.\d+)?)\s*(ثانیه|دقیقه|ساعت)\s*(?:دیگه|دیگر)?\s*تایمر")

OPEN_EN = re.compile(r"^(?:open|launch|start|go\s+to|goto)\s+(.+)$", re.I)
OPEN_FA = re.compile(r"^(?:باز\s*کن|بازش\s*کن|برو\s+به|برو)\s+(.+)$")
OPEN_FA2 = re.compile(
    r"^(.+?)\s+را\s+(?:باز\s*کن|بازش\s*کن|نشان\s+بده)$")
OPEN_FILE_EN = re.compile(
    r"^(?:open|show)\s+(?:the\s+)?file\s+(.+)$", re.I)
OPEN_FILE_FA = re.compile(
    r"^(?:فایل)\s+(.+?)\s+را\s+(?:باز\s*کن|نشان\s+بده)$")
OPEN_DIR_EN = re.compile(
    r"^(?:open|launch|start)\s+(?:the\s+)?(?:folder|directory)\s+(.+)$", re.I)
OPEN_DIR_FA = re.compile(
    r"^(?:پوشه|فولدر|دایرکتوری)\s+(.+?)\s+را\s+(?:باز\s*کن)$")

SEARCH_EN = re.compile(
    r"^(?:search|google|look\s+up|find)(?:\s+the\s+web|\s+online)?"
    r"(?:\s+for)?\s+(.+)$", re.I)
SEARCH_FA = re.compile(
    r"^(?:جست\s*و\s*جو|جستجو|سرچ)(?:\s+کن)?(?:\s+برای)?\s+(.+)$")
SEARCH_FA2 = re.compile(
    r"^(.+?)\s+را\s+(?:جست\s*و\s*جو|جستجو|سرچ)\s+کن$")

READ_EN = re.compile(
    r"^(?:read|show|cat)(?:\s+me)?(?:\s+the)?\s+(?:file|contents\s+of)\s+(.+)$",
    re.I)
READ_EN2 = re.compile(r"^(?:read|cat)\s+((?:[A-Za-z]:\\|~|\.{1,2}[/\\]).+)$", re.I)
READ_EN3 = re.compile(r"^(?:read|cat|show)\s+(?:me\s+)?(.+)$", re.I)
READ_FA = re.compile(
    r"^(?:فایل)\s+(.+?)\s+را\s+(?:بخوان|نشان\s+بده)$")
READ_FA2 = re.compile(r"^(?:بخوان)\s+(.+)$")

LIST_EN = re.compile(
    r"^(?:list|show)\s+(?:the\s+)?(?:files\s+in|contents\s+of|directory|folder)"
    r"\s+(.+)$", re.I)
LIST_EN2 = re.compile(r"^(?:ls|dir)\s+(.+)$", re.I)
LIST_EN3 = re.compile(r"^list\s+(.+)$", re.I)
LIST_FA = re.compile(
    r"^(?:لیست|فهرست)\s+(?:فایل(?:ها|های)?\s+)?(.+)$")
LIST_EN4 = re.compile(
    r"^(?:show|list)\s+(?:the\s+)?(?:folder|directory)\s+(.+)$", re.I)
LIST_FA2 = re.compile(
    r"^(?:پوشه|فولدر|دایرکتوری)\s+(.+?)\s+را\s+"
    r"(?:نشان\s+بده|لیست\s+کن|ببینم)$")

CLIP_SET_EN = re.compile(r"^(?:copy|clipboard\s+set)\s+(.+)$", re.I)
CLIP_GET_EN = re.compile(
    r"^(?:read|show|what(?:'s|\s+is))\s+(?:on\s+)?(?:the\s+)?clipboard$", re.I)
CLIP_SET_FA = re.compile(r"^(?:کپی\s*کن|کپی)\s+(.+)$")
CLIP_GET_FA = re.compile(
    r"^(?:کلیپ\s*بورد|کلیپبورد)(?:\s+را)?\s+(?:بخوان|نشان\s+بده)$")

WRITE_EN = re.compile(
    r"^(?:write|save)\s+(.+)\s+(?:to|into|in)\s+(?:the\s+)?"
    r"(?:file\s+)?(.+)$", re.I)

SHELL_EN = re.compile(
    r"^(?:run|execute|shell|cmd|powershell)\s+(?:command\s+)?(.+)$", re.I)
SHELL_FA = re.compile(r"^(?:اجرا\s*کن|شل|دستور)\s+(.+)$")

TIME_EN = re.compile(
    r"^(?:what(?:'s|\s+is)\s+the\s+time|what\s+time\s+is\s+it|time)$", re.I)
DATE_EN = re.compile(
    r"^(?:what(?:'s|\s+is)\s+(?:the\s+)?date|what(?:'s|\s+is)\s+today'?s\s+date"
    r"|date|today|what\s+day\s+is\s+it)$", re.I)
TIME_FA = re.compile(
    r"^(?:ساعت\s+چند(?:ه|است)?|چه\s+ساعتی\s+است|الان\s+ساعت\s+چند(?:ه|است)?"
    r"|زمان)$")
DATE_FA = re.compile(r"^(?:تاریخ(?:\s+امروز)?|امروز\s+چندم(?:ه|است)?)$")

MEDIA_EN = re.compile(
    r"^(?:media\s+)?(play|pause|resume|next|previous|mute|unmute)"
    r"(?:\s+(?:track|song|music|media))?$", re.I)
NEXT_EN = re.compile(r"^(next|previous)\s+(?:track|song)$", re.I)
VOLUME_EN = re.compile(
    r"^(?:turn\s+(?:the\s+)?volume\s+)?volume\s+(up|down)$", re.I)
VOLUME_EN2 = re.compile(r"^turn\s+(?:the\s+)?volume\s+(up|down)$", re.I)
MEDIA_FA = re.compile(r"^(پخش|پلی|ادامه|توقف|مکث|پاز|بعدی|قبلی|بی\s*صدا)$")
VOLUME_FA = re.compile(r"^(?:صدای?|صدا\s+را)\s+(کم|زیاد)\s+کن$")
VOLUME_FA2 = re.compile(
    r"^(?:صدای?|صدا\s+را)\b.*?\b(کم|زیاد)\s+کن$")
MEDIA_EN2 = re.compile(
    r"^(mute|unmute|pause|resume|play)\s+(?:the\s+)?"
    r"(?:sound|audio|music|media|playback)$", re.I)

STOP_TRAILING = re.compile(r"\s+(?:please|لطفا|لطفاً)$", re.I)


def _timer(seconds, label=""):
    return LocalIntent("set_timer", {"seconds": float(seconds),
                                     "label": label or ""},
                       note="timer")


def parse_local(text, allow_shell=True):
    """Parse a command without a model. Returns LocalIntent or None."""
    raw = normalize(text)
    raw = STOP_TRAILING.sub("", raw)
    if not raw:
        return None

    m = TIMER_EN.match(raw)
    if m:
        unit = UNITS.get(m.group(2).lower())
        if unit:
            return _timer(float(m.group(1)) * unit, "")
    m = TIMER_FA.match(raw) or TIMER_FA2.match(raw)
    if m:
        unit = UNITS.get(m.group(2))
        if unit:
            return _timer(float(m.group(1)) * unit, "")

    if TIME_EN.match(raw) or TIME_FA.match(raw):
        return LocalIntent("get_datetime", {"kind": "time"})
    if DATE_EN.match(raw) or DATE_FA.match(raw):
        return LocalIntent("get_datetime", {"kind": "date"})

    m = CLIP_SET_EN.match(raw) or CLIP_SET_FA.match(raw)
    if m:
        return LocalIntent("clipboard", {"action": "set", "text": m.group(1)})
    if CLIP_GET_EN.match(raw) or CLIP_GET_FA.match(raw):
        return LocalIntent("clipboard", {"action": "get"})

    m = VOLUME_EN.match(raw) or VOLUME_EN2.match(raw)
    if m:
        action = "volume_up" if m.group(1).lower() == "up" else "volume_down"
        return LocalIntent("media", {"action": action})
    m = VOLUME_FA.match(raw) or VOLUME_FA2.match(raw)
    if m:
        action = "volume_down" if m.group(1) == "کم" else "volume_up"
        return LocalIntent("media", {"action": action})
    m = NEXT_EN.match(raw)
    if m:
        return LocalIntent("media",
                           {"action": "next" if m.group(1).lower() == "next"
                            else "previous"})
    m = MEDIA_EN.match(raw) or MEDIA_EN2.match(raw)
    if m:
        action = m.group(1).lower()
        action = {"play": "play_pause", "pause": "play_pause",
                  "resume": "play_pause", "unmute": "mute"}.get(action, action)
        return LocalIntent("media", {"action": action})
    m = MEDIA_FA.match(raw)
    if m:
        word = m.group(1)
        action = {
            "پخش": "play_pause", "پلی": "play_pause", "ادامه": "play_pause",
            "توقف": "play_pause", "مکث": "play_pause", "پاز": "play_pause",
            "بعدی": "next", "قبلی": "previous",
        }.get(word, "mute")
        if "بی" in word:
            action = "mute"
        return LocalIntent("media", {"action": action})

    if allow_shell:
        m = SHELL_EN.match(raw) or SHELL_FA.match(raw)
        if m:
            return LocalIntent("run_shell", {"command": m.group(1)})

    m = (OPEN_DIR_EN.match(raw) or OPEN_DIR_FA.match(raw) or
         OPEN_FILE_EN.match(raw) or OPEN_FILE_FA.match(raw))
    if m:
        return LocalIntent("open_path", {"path": m.group(1)})
    m = WRITE_EN.match(raw)
    if m and looks_like_path(m.group(2)):
        return LocalIntent("write_file", {"path": m.group(2),
                                          "content": m.group(1)})
    m = READ_EN.match(raw) or READ_EN2.match(raw) or READ_FA.match(raw) or \
        READ_FA2.match(raw)
    if m:
        return LocalIntent("read_file", {"path": m.group(1)})
    m = READ_EN3.match(raw)
    if m and looks_like_path(m.group(1)):
        return LocalIntent("read_file", {"path": m.group(1)})
    m = (LIST_EN.match(raw) or LIST_EN2.match(raw) or LIST_EN4.match(raw) or
         LIST_EN3.match(raw) or LIST_FA.match(raw) or LIST_FA2.match(raw))
    if m:
        return LocalIntent("list_dir", {"path": m.group(1)})

    m = SEARCH_EN.match(raw) or SEARCH_FA.match(raw) or SEARCH_FA2.match(raw)
    if m:
        return LocalIntent("web_search", {"query": m.group(1)})

    m = OPEN_EN.match(raw) or OPEN_FA.match(raw) or OPEN_FA2.match(raw)
    if m:
        target = clean_target(m.group(1).strip().rstrip(".!?"))
        if not target:
            return None
        if is_url_like(target):
            return LocalIntent("open_url", {"url": target})
        if looks_like_path(target):
            return LocalIntent("open_path", {"path": target})
        return LocalIntent("open_app", {"name": target})
    return None


def search_url(query):
    return "https://duckduckgo.com/?q=" + quote(query)
