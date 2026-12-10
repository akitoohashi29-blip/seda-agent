#!/usr/bin/env python3
"""Local picture galleries for site API results.

Digikala's search response includes the official product image for each
listing. This module builds one local HTML page that points at those official
image URLs and opens it in the default browser, so the gallery appears at once
and the pictures load progressively from Digikala's CDN. A normal Digikala
search also shows one main official picture inside the floating answer card;
the gallery is a separate window with titles, prices, and links.
"""

from __future__ import annotations

import hashlib
import html
import io
import os
import re
import tempfile
import threading
import webbrowser
from pathlib import Path

import site_api

GALLERY_DIR = Path(tempfile.gettempdir()) / "siri-pictures"
MAX_IMAGES = 8
CARD_CACHE_LIMIT = 8
_CARD_CACHE = {}
_CARD_LOCK = threading.Lock()
_SITE_ALIASES = (
    "digikala", "digi kala", "دیجی کالا", "دی جی کالا",
)
_PICTURE_PREFIXES = ("عکس", "تصویر", "پیکچر", "picture", "photo", "image")
_PICTURE_FILLERS = {
    "show", "see", "display", "give", "get", "want", "wanna", "please",
    "me", "us", "the", "of", "for", "on", "from", "with", "and", "my",
    "search", "find", "look", "up",
    "نشون", "نشان", "بده", "بدید", "ببینم", "ببین", "میخوام", "میخواهم",
    "لطفا", "لطفاً", "برام", "واسه", "برای", "از", "با", "و", "رو", "را",
    "یه", "یک", "هم", "ها", "های", "هاش", "هاشو", "ش", "شو",
    "سرچ", "جستجو", "جست", "بنویس", "نویس", "بگرد", "پیدا", "کن", "کنید",
}
_PICTURE_BLOCKERS = {
    "open", "launch", "start", "visit", "click", "buy", "purchase",
    "download", "install", "باز", "بازش", "بازکن", "برو", "کلیک", "بخر",
    "خرید", "دانلود", "نصب",
}
_GALLERY_WORDS = {
    "gallery", "all", "every", "گالری", "همه", "همش", "همه‌ش", "تمام",
}


def _normalize(text):
    text = str(text or "").replace("\u200c", " ").replace("\u200d", " ")
    text = text.translate(str.maketrans("ي", "ی")).translate(
        str.maketrans("ك", "ک"))
    return re.sub(r"\s+", " ", text).strip().lower()


def _tokens(text):
    edge = " \t\r\n.,!?;:،؛؟…\"'«»()[]{}<>-"
    return [token.strip(edge) for token in _normalize(text).split(" ")
            if token.strip(edge)]


def _is_picture(token):
    return token.startswith(_PICTURE_PREFIXES)


def match_command(text, fallback_query=""):
    """Return (tool, args) for an obvious Digikala picture request.

    ``fallback_query`` lets a follow-up such as “عکس‌هاش رو نشون بده” reuse
    the product words from the previous Digikala search.
    """
    tokens = _tokens(text)
    if not tokens or not any(_is_picture(token) for token in tokens):
        return None
    site = [_tokens(alias) for alias in _SITE_ALIASES]
    site = [phrase for phrase in site if phrase]
    has_site = False
    for phrase in sorted(site, key=len, reverse=True):
        size = len(phrase)
        index = 0
        while index <= len(tokens) - size:
            if tokens[index:index + size] == phrase:
                del tokens[index:index + size]
                has_site = True
            else:
                index += 1
    gallery = any(token in _GALLERY_WORDS for token in tokens)
    tokens = [token for token in tokens
              if not _is_picture(token) and token not in _PICTURE_FILLERS
              and token not in _GALLERY_WORDS]
    if any(token in _PICTURE_BLOCKERS for token in tokens):
        return None
    query = " ".join(tokens).strip()
    if not query:
        query = " ".join(str(fallback_query or "").split())
    elif not has_site:
        return None
    if len(query) < 2 or len(query) > 120:
        return None
    if not re.search(r"[0-9a-z\u0600-\u06ff]", query):
        return None
    tool = "digikala_pictures" if gallery else "digikala_search"
    return tool, {"query": query}


def _safe_link(url):
    url = str(url or "").strip()
    return url if re.match(r"^https?://", url, re.I) else ""


def _official_url(url):
    """Ask Digikala's image CDN for a larger official rendition."""
    url = str(url or "").strip()
    if url.startswith("//"):
        url = "https:" + url
    url = _safe_link(url)
    if not url:
        return ""
    if "x-oss-process=" in url:
        url = re.sub(r"([hw])_\d+", r"\1_1200", url)
    return url


def _card_url(url):
    """Request a small official rendition for the floating card."""
    url = _official_url(url)
    if not url:
        return ""
    if "x-oss-process=" in url:
        return re.sub(r"([hw])_\d+", r"\1_240", url)
    sep = "&" if "?" in url else "?"
    return url + f"{sep}x-oss-process=image/resize,m_lfit,h_240,w_240"


def card_image(query, ctx):
    """Download one main product picture for the answer card.

    Returns a PIL image, or None when the picture cannot be loaded. The
    search response is already cached, so this only adds one small download.
    """
    cfg = ((getattr(ctx, "config", None) or {}).get("site_api") or {})
    if not cfg.get("enabled", True):
        return None
    log = getattr(ctx, "log", None) or (lambda *_: None)
    try:
        _site, _action, _values, _data, rows = site_api.fetch_rows(
            "digikala_search", {"query": query}, ctx, limit=1)
    except site_api.ApiError as exc:
        log(f"pictures: card search failed: {exc}")
        return None
    if not rows:
        return None
    url = _card_url(rows[0][1].get("image"))
    if not url:
        return None
    with _CARD_LOCK:
        cached = _CARD_CACHE.get(url)
    if cached is not None:
        return cached
    try:
        from PIL import Image
        raw, _content = site_api.fetch_bytes(
            url, cfg, timeout=8, max_bytes=1500000, log=log)
        image = Image.open(io.BytesIO(raw))
        image.load()
        image = image.convert("RGB")
    except Exception as exc:
        log(f"pictures: card image failed: {exc}")
        return None
    with _CARD_LOCK:
        _CARD_CACHE[url] = image
        while len(_CARD_CACHE) > CARD_CACHE_LIMIT:
            _CARD_CACHE.pop(next(iter(_CARD_CACHE)))
    log(f"pictures: card image {image.width}x{image.height}")
    return image


def _page(query, rows, images):
    cards = []
    for index, ((_line, fields), image) in enumerate(zip(rows, images), 1):
        title = html.escape(str(fields.get("title") or "محصول دیجی‌کالا"))
        price = html.escape(str(fields.get("price") or "ناموجود"))
        link = _safe_link(fields.get("url"))
        if image:
            picture = (
                f'<img src="{html.escape(image, quote=True)}" '
                f'alt="{title}" loading="lazy">'
            )
        else:
            picture = '<div class="noimg">بدون تصویر</div>'
        visit = ""
        if link:
            visit = (f'<a href="{html.escape(link, quote=True)}" '
                     f'target="_blank" rel="noopener">'
                     f'مشاهده در دیجی‌کالا</a>')
        cards.append(f"""
        <article class="card">
          <div class="rank">{index}</div>
          <div class="photo">{picture}</div>
          <div class="body">
            <h2 dir="auto">{title}</h2>
            <p class="price">{price}</p>
            <p class="badge">تصویر رسمی دیجی‌کالا</p>
            {visit}
          </div>
        </article>""")
    safe_query = html.escape(query)
    return f"""<!doctype html>
<html lang="fa" dir="rtl">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Digikala pictures — {safe_query}</title>
<style>
  :root {{ color-scheme: dark; }}
  * {{ box-sizing: border-box; }}
  body {{
    margin: 0; padding: 28px;
    background: radial-gradient(circle at 20% 0%, #1d2b46, #070b14 60%);
    color: #f4f7ff; font-family: Tahoma, "Segoe UI", sans-serif;
    min-height: 100vh;
  }}
  header {{ max-width: 1180px; margin: 0 auto 22px; }}
  h1 {{ margin: 0 0 6px; font-size: 26px; font-weight: 650; }}
  .sub {{ color: #9fb0cf; font-size: 14px; }}
  .grid {{
    max-width: 1180px; margin: 0 auto;
    display: grid; grid-template-columns: repeat(auto-fill, minmax(210px, 1fr));
    gap: 16px;
  }}
  .card {{
    position: relative; overflow: hidden; border-radius: 18px;
    background: rgba(255,255,255,.075);
    border: 1px solid rgba(255,255,255,.12);
    box-shadow: 0 18px 50px rgba(0,0,0,.28);
  }}
  .rank {{
    position: absolute; z-index: 2; top: 10px; right: 10px;
    width: 28px; height: 28px; border-radius: 9px;
    display: grid; place-items: center;
    background: rgba(7,11,20,.78); color: #cfe0ff; font-size: 13px;
  }}
  .photo {{
    aspect-ratio: 1; display: grid; place-items: center;
    background: #fff; padding: 12px;
  }}
  .photo img {{ max-width: 100%; max-height: 100%; object-fit: contain; }}
  .noimg {{ color: #778; font-size: 13px; }}
  .body {{ padding: 12px 14px 16px; }}
  h2 {{
    margin: 0 0 8px; font-size: 14px; line-height: 1.65; font-weight: 600;
    min-height: 46px;
  }}
  .price {{ margin: 0 0 7px; color: #9ee6c7; font-size: 15px; font-weight: 700; }}
  .badge {{ margin: 0 0 10px; color: #7f93b6; font-size: 11px; }}
  a {{ color: #8fc4ff; font-size: 13px; text-decoration: none; }}
  a:hover {{ text-decoration: underline; }}
</style>
</head>
<body>
<header>
  <h1>تصاویر رسمی دیجی‌کالا</h1>
  <div class="sub">نتایج برای «{safe_query}» — تصاویر از صفحه رسمی محصول</div>
</header>
<main class="grid">{''.join(cards)}</main>
</body>
</html>
"""


def build_gallery(query, rows, log=None, count=5):
    """Build the local gallery page and return its path."""
    log = log or (lambda *_: None)
    count = max(1, min(MAX_IMAGES, int(count or 5)))
    rows = list(rows)[:count]
    images = [
        _official_url(fields.get("image"))
        for _line, fields in rows
    ]
    GALLERY_DIR.mkdir(parents=True, exist_ok=True)
    key = hashlib.sha1(
        f"{query}|{count}|{len(rows)}".encode("utf-8")).hexdigest()[:16]
    path = GALLERY_DIR / f"digikala-{key}.html"
    path.write_text(_page(query, rows, images), encoding="utf-8")
    log(f"pictures: wrote {path.name} ({path.stat().st_size}B)")
    return path


def show_digikala(query, ctx, count=5, open_file=True):
    query = " ".join(str(query or "").split())
    if not query:
        return "ERROR: missing Digikala search words."
    cfg = ((getattr(ctx, "config", None) or {}).get("site_api") or {})
    if not cfg.get("enabled", True):
        return "ERROR: API skills are disabled in config."
    log = getattr(ctx, "log", None) or (lambda *_: None)
    try:
        _site, _action, _values, _data, rows = site_api.fetch_rows(
            "digikala_search", {"query": query}, ctx, limit=count)
    except site_api.ApiError as exc:
        return f"ERROR: {exc}"
    if not rows:
        return f"No Digikala products matched '{query}'."
    path = build_gallery(query, rows, log, count=count)
    if open_file:
        log(f"pictures: opening {path.name}")
        try:
            if hasattr(os, "startfile"):
                os.startfile(str(path))
            else:
                webbrowser.open(path.as_uri())
            log("pictures: gallery opened")
        except Exception as exc:
            log(f"pictures: cannot open gallery: {exc}")
            return (f"Saved a picture gallery for '{query}' at {path}.")
    return (f"Opened a gallery with {len(rows)} official Digikala picture(s) "
            f"for \"{query}\".")
