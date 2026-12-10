#!/usr/bin/env python3
"""Siri's floating glass pill.

The pill is rendered with Pillow and shown through a per-pixel-alpha Win32
layered window, giving real transparency, soft shadows and anti-aliased edges.
The desktop behind the pill is captured once per session and blurred to make a
convincing frosted-glass surface.
"""

from __future__ import annotations

import ctypes
import math
import re
import threading
import time
import unicodedata
from dataclasses import dataclass
from pathlib import Path

import numpy as np
from PIL import (Image, ImageChops, ImageDraw, ImageEnhance, ImageFilter,
                 ImageFont, ImageGrab)

try:
    import arabic_reshaper
    from bidi.algorithm import get_display
except Exception:  # pragma: no cover
    arabic_reshaper = None
    get_display = None

BASE = Path(__file__).resolve().parent
FONT_DIR = BASE / "fonts"

# ---------------------------------------------------------------------------
# Design tokens, in logical pixels at 96 dpi (matched to the reference)
# ---------------------------------------------------------------------------
BASE_H = 60.0
TOP_MARGIN = 10.0
MIN_W = 300.0
MAX_W = 620.0
PAD = 18.0
CORNER_R = 20.0

MIC_CX = 36.0
MIC_RING_R = 25.0
MIC_DISC_R = 21.5

TEXT_X = 76.0
RIGHT_ZONE = 124.0
TEXT_TOP = 18.0
STATUS_H = 11.5
STATUS_GAP = 3.0
LINE_H = 15.0
MAX_EXTRA_LINES = 5

IMG_BOX = 68.0
IMG_GAP = 12.0
IMG_RADIUS = 14.0

TIMER_W = 34.0
TIMER_H = 18.5
TIMER_FROM_RIGHT = 96.0
DIVIDER_FROM_RIGHT = 68.0
PAUSE_FROM_RIGHT = 51.0
STOP_FROM_RIGHT = 23.0
STOP_R = 11.2
DIVIDER_H = 27.0

INK = (247, 250, 255)
MUTED = (204, 208, 229)
DIM = (150, 160, 185)
BLUE = (63, 163, 255)
BLUE_CORE = (88, 180, 255)
BLUE_DOT = (62, 156, 255)
RED = (250, 74, 68)

RTL_RE = re.compile("[\u0590-\u08ff\ufb1d-\ufdff\ufe70-\ufefc]")


def clamp(v, lo, hi):
    return max(lo, min(hi, v))


def is_rtl(text):
    """True when the text contains right-to-left characters."""
    return bool(RTL_RE.search(text or ""))


def base_rtl(text):
    """Paragraph direction from the first strong character."""
    for ch in text or "":
        direction = unicodedata.bidirectional(ch)
        if direction in ("R", "AL"):
            return True
        if direction == "L":
            return False
    return False


def visual(text, bidi):
    if not bidi or not text:
        return text or ""
    if arabic_reshaper is None or get_display is None:
        return text
    try:
        return get_display(arabic_reshaper.reshape(text))
    except Exception:
        return text


@dataclass
class Line:
    logical: str
    display: str
    width: float


@dataclass
class Layout:
    w: int
    h: int
    lines: list
    rtl: bool
    font: object
    block_top: int
    status_base: int
    text_base: int
    text_x: int = 0
    image_box: int = 0


@dataclass
class Backdrop:
    image: object
    x: float
    y: float
    factor: float


class Theme:
    """Fonts, dimensions and text layout for a given DPI scale."""

    def __init__(self, scale):
        self.s = float(scale)
        self._fonts = {}

        def px(v):
            return max(1, int(v * self.s + 0.5))

        self.px = px
        self.pad = px(PAD)
        self.corner_r = px(CORNER_R)
        self.base_h = px(BASE_H)
        self.top_margin = px(TOP_MARGIN)
        self.min_w = px(MIN_W)
        self.max_w = px(MAX_W)
        self.max_h = px(BASE_H + MAX_EXTRA_LINES * LINE_H)
        self.text_x = px(TEXT_X)
        self.img_box = px(IMG_BOX)
        self.img_gap = px(IMG_GAP)
        self.right_zone = px(RIGHT_ZONE)
        self.ctrl_zone = self.right_zone + px(10.0)
        self.status_h = px(STATUS_H)
        self.gap = px(STATUS_GAP)
        self.line_h = px(LINE_H)
        self.mic_cx = px(MIC_CX)
        self.mic_ring_r = px(MIC_RING_R)
        self.mic_disc_r = px(MIC_DISC_R)
        self.timer_w = px(TIMER_W)
        self.timer_h = px(TIMER_H)
        self.timer_from_right = px(TIMER_FROM_RIGHT)
        self.divider_from_right = px(DIVIDER_FROM_RIGHT)
        self.pause_from_right = px(PAUSE_FROM_RIGHT)
        self.stop_from_right = px(STOP_FROM_RIGHT)
        self.stop_r = px(STOP_R)
        self.divider_h = px(DIVIDER_H)

        self.status_font = self.font("Inter-Medium.ttf", 9.8)
        self.body_font = self.font("Inter-Regular.ttf", 11.2)
        self.fa_status = self.font("Vazirmatn-Medium.ttf", 10.4)
        self.fa_body = self.font("Vazirmatn-Regular.ttf", 11.8)
        self.timer_font = self.font("Inter-Medium.ttf", 9.2)

    def font(self, name, size):
        key = (name, int(size * self.s + 0.5))
        if key not in self._fonts:
            self._fonts[key] = ImageFont.truetype(str(FONT_DIR / name), key[1])
        return self._fonts[key]

    # -- text ------------------------------------------------------------
    def _measure(self, text, font, bidi):
        return font.getlength(visual(text, bidi))

    @staticmethod
    def cap_height(font):
        box = font.getbbox("H", anchor="ls")
        return max(1, -box[1])

    def _wrap(self, text, max_w, font, bidi):
        out = []
        for para in text.split("\n"):
            words = para.split(" ")
            line = ""
            for word in words:
                cand = (line + " " + word).strip() if line else word
                if self._measure(cand, font, bidi) <= max_w:
                    line = cand
                    continue
                if line:
                    out.append(line)
                    line = ""
                if self._measure(word, font, bidi) <= max_w:
                    line = word
                else:
                    # hard-break a single over-long token
                    piece = ""
                    for ch in word:
                        if self._measure(piece + ch, font, bidi) <= max_w or not piece:
                            piece += ch
                        else:
                            out.append(piece)
                            piece = ch
                    line = piece
            if line:
                out.append(line)
        return out or ([""] if text else [])

    def layout(self, text, status, max_w=None, max_lines=None,
               keep_start=False, image=False):
        text = text or ""
        rtl = base_rtl(text)
        bidi = is_rtl(text)
        font = self.fa_body if bidi else self.body_font
        max_w = max_w or self.max_w
        image_box = self.img_box if image else 0
        extra = self.img_box + self.img_gap if image else 0
        text_x = self.text_x + extra
        full = visual(text, bidi)
        full_w = font.getlength(full) if text else 0.0
        max_text = max_w - text_x - self.right_zone
        min_w = self.min_w + extra
        if not text:
            raw = []
            w = int(min_w)
        elif full_w <= max_text:
            raw = [text]
            w = int(clamp(text_x + full_w + self.right_zone,
                          min_w, max_w))
        else:
            raw = self._wrap(text, max_text, font, bidi)
            w = int(max_w)

        max_h = self.max_h
        if max_lines:
            max_h = self.base_h + max(0, int(max_lines) - 1) * self.line_h
        limit = 1 + (max_h - self.base_h) // self.line_h
        truncated = len(raw) > limit
        if truncated:
            raw = raw[:limit] if keep_start else raw[-limit:]
        raw = raw or []
        count = max(1, len(raw))
        h = min(max_h, self.base_h + (count - 1) * self.line_h)
        if image:
            h = max(h, image_box + self.px(12))

        lines = []
        for i, item in enumerate(raw):
            if truncated:
                if keep_start and i == len(raw) - 1:
                    item = item + " …"
                elif not keep_start and i == 0:
                    item = "… " + item
            lines.append(Line(item, visual(item, bidi),
                              font.getlength(visual(item, bidi))))
        if truncated:
            w = int(max_w)

        if text:
            block_h = self.status_h + self.gap + count * self.line_h
            top = int(round((h - block_h) / 2.0 - 1.0 * self.s))
        else:
            block_h = self.status_h
            top = int(round((h - block_h) / 2.0 + 0.5 * self.s))
        status_base = top + self.cap_height(self.status_font)
        text_base = top + self.px(TEXT_TOP) + self.cap_height(font)
        return Layout(w, h, lines, rtl, font, top, status_base, text_base,
                      text_x, image_box)

    def status_width(self, status, rtl=False):
        font = self.fa_status if is_rtl(status) else self.status_font
        return font.getlength(visual(status, is_rtl(status)))


# ---------------------------------------------------------------------------
# small drawing helpers
# ---------------------------------------------------------------------------
def rounded_mask(w, h, radius, ss=2):
    w, h = max(1, int(w)), max(1, int(h))
    im = Image.new("L", (w * ss, h * ss), 0)
    ImageDraw.Draw(im).rounded_rectangle(
        (0, 0, w * ss - 1, h * ss - 1), radius=max(0, int(radius * ss)), fill=255)
    return im.resize((w, h), Image.LANCZOS)


def circle_mask(d, ss=4):
    d = max(1, int(d))
    im = Image.new("L", (d * ss, d * ss), 0)
    ImageDraw.Draw(im).ellipse((0, 0, d * ss - 1, d * ss - 1), fill=255)
    return im.resize((d, d), Image.LANCZOS)


def vgrad_alpha(w, h, top, bottom):
    w, h = max(1, int(w)), max(1, int(h))
    col = Image.new("L", (1, h))
    px = col.load()
    for y in range(h):
        t = y / max(1, h - 1)
        px[0, y] = int(top + (bottom - top) * t)
    return col.resize((w, h))


def radial_glow(d, color, peak, power=2.0):
    d = max(1, int(d))
    yy, xx = np.mgrid[0:d, 0:d]
    cx = cy = (d - 1) / 2.0
    r = np.sqrt((xx - cx) ** 2 + (yy - cy) ** 2) / (d / 2.0)
    a = (np.clip(1.0 - r, 0, 1) ** power * peak).astype(np.uint8)
    im = Image.new("RGBA", (d, d), color + (0,))
    im.putalpha(Image.fromarray(a, "L"))
    return im


def linear_rgba(size, top_color, bottom_color):
    w, h = max(1, int(size[0])), max(1, int(size[1]))
    a, b = np.array(top_color, np.float32), np.array(bottom_color, np.float32)
    t = np.linspace(0, 1, h, dtype=np.float32)[:, None, None]
    arr = (a[None, None, :] * (1 - t) + b[None, None, :] * t)
    arr = np.repeat(arr.astype(np.uint8), w, axis=1)
    return Image.fromarray(arr, "RGBA")


# ---------------------------------------------------------------------------
# microphone + controls
# ---------------------------------------------------------------------------
def mic_patch(theme, state, phase, agent=False):
    s = theme.s
    rr, dr = theme.mic_ring_r, theme.mic_disc_r
    gs = rr / (36.4 * s)
    glow_pad = int(13 * s)
    size = int(2 * (rr + glow_pad))
    center = size / 2.0
    ss = 3
    up = size * ss
    cx = cy = up / 2.0

    # dark circular backing with a soft top-to-bottom shade
    disc = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    dsize = max(2, int(dr * 2))
    grad = linear_rgba((dsize, dsize), (38, 56, 87, 246), (12, 20, 38, 246))
    grad.putalpha(circle_mask(dsize, 4))
    disc.alpha_composite(grad, (int(center - dr), int(center - dr)))
    # faint blue inner rim
    rim = Image.new("RGBA", (size * 2, size * 2), (0, 0, 0, 0))
    ImageDraw.Draw(rim).ellipse(
        (cx * 2 - dr * 2 + 2, cy * 2 - dr * 2 + 2,
         cx * 2 + dr * 2 - 2, cy * 2 + dr * 2 - 2),
        outline=(66, 134, 220, 55), width=max(2, int(3 * s * gs)))
    disc.alpha_composite(rim.resize((size, size), Image.LANCZOS))

    layer = Image.new("RGBA", (up, up), (0, 0, 0, 0))
    d = ImageDraw.Draw(layer)
    listening = state == "listening"
    breathe = 0.5 + 0.5 * math.sin(phase * 2 * math.pi) if listening else 0.0
    ring_r = rr * ss + (0.6 * s * ss * gs * (breathe - 0.5) if listening else 0)
    if state == "paused":
        ring_color = (150, 164, 190, 150)
        ring_alpha = 0.0
    elif state == "done":
        ring_color = (116, 154, 214, 150)
        ring_alpha = 0.0
    else:
        ring_color = (35, 167, 255, 255)
        ring_alpha = 0.55 + 0.35 * breathe

    # outer glow ring
    if ring_alpha:
        glow = Image.new("RGBA", (up, up), (0, 0, 0, 0))
        gd = ImageDraw.Draw(glow)
        gd.ellipse((cx - ring_r, cy - ring_r, cx + ring_r, cy + ring_r),
                   outline=(44, 165, 255, int(255 * ring_alpha)),
                   width=max(2, int(10.0 * s * ss * gs)))
        glow = glow.filter(ImageFilter.GaussianBlur(8.5 * s * ss * gs))
        layer.alpha_composite(glow)
        wide = Image.new("RGBA", (up, up), (0, 0, 0, 0))
        wd = ImageDraw.Draw(wide)
        wd.ellipse((cx - ring_r, cy - ring_r, cx + ring_r, cy + ring_r),
                   outline=(38, 148, 255, int(135 * ring_alpha)),
                   width=max(2, int(15.0 * s * ss * gs)))
        wide = wide.filter(ImageFilter.GaussianBlur(17.0 * s * ss * gs))
        layer.alpha_composite(wide)
        halo = Image.new("RGBA", (up, up), (0, 0, 0, 0))
        hd = ImageDraw.Draw(halo)
        hd.ellipse((cx - ring_r, cy - ring_r, cx + ring_r, cy + ring_r),
                   outline=(66, 160, 255, 70), width=max(1, int(1.4 * s * ss * gs)))
        halo = halo.filter(ImageFilter.GaussianBlur(1.4 * s * ss * gs))
        layer.alpha_composite(halo)

    d.ellipse((cx - ring_r, cy - ring_r, cx + ring_r, cy + ring_r),
              outline=ring_color, width=max(2, int(2.6 * s * ss * gs)))

    if agent:
        # a four-point sparkle instead of the microphone
        def sparkle(sx, sy, r1, r2):
            pts = [(sx, sy - r1), (sx + r2, sy - r2), (sx + r1, sy),
                   (sx + r2, sy + r2), (sx, sy + r1), (sx - r2, sy + r2),
                   (sx - r1, sy), (sx - r2, sy - r2)]
            d.polygon(pts, fill=(242, 249, 255, 255))

        sparkle(cx, cy - 1.2 * s * ss * gs, 10.4 * s * ss * gs,
                2.7 * s * ss * gs)
        sparkle(cx + 7.8 * s * ss * gs, cy + 7.6 * s * ss * gs,
                3.9 * s * ss * gs, 1.1 * s * ss * gs)
        layer = layer.resize((size, size), Image.LANCZOS)
        out = Image.new("RGBA", (size, size), (0, 0, 0, 0))
        out.alpha_composite(disc)
        out.alpha_composite(layer)
        return out

    # glyph (capsule / cradle / stem / base)
    white = (252, 254, 255, 255)
    gw, gh = 10.8 * s * ss * gs, 19.8 * s * ss * gs
    top = cy - 13.0 * s * ss * gs
    d.rounded_rectangle((cx - gw / 2, top, cx + gw / 2, top + gh),
                        radius=gw / 2, fill=white)
    arc_r = 9.4 * s * ss * gs
    aw = max(2, int(2.3 * s * ss * gs))
    abox = (cx - arc_r, cy + 6.8 * s * ss * gs - arc_r,
            cx + arc_r, cy + 6.8 * s * ss * gs + arc_r)
    d.arc(abox, start=0, end=180, fill=white, width=aw)
    d.ellipse((cx - arc_r - aw / 2, cy + 6.8 * s * ss * gs - aw / 2,
               cx - arc_r + aw / 2, cy + 6.8 * s * ss * gs + aw / 2), fill=white)
    d.ellipse((cx + arc_r - aw / 2, cy + 6.8 * s * ss * gs - aw / 2,
               cx + arc_r + aw / 2, cy + 6.8 * s * ss * gs + aw / 2), fill=white)
    stem_w = 2.3 * s * ss * gs
    d.rounded_rectangle((cx - stem_w / 2, cy + 16.2 * s * ss * gs,
                         cx + stem_w / 2, cy + 18.4 * s * ss * gs),
                        radius=stem_w / 2, fill=white)
    base_w = 13.8 * s * ss * gs
    d.rounded_rectangle((cx - base_w / 2, cy + 18.7 * s * ss * gs,
                         cx + base_w / 2, cy + 20.0 * s * ss * gs),
                        radius=1.0 * s * ss * gs, fill=white)

    layer = layer.resize((size, size), Image.LANCZOS)
    out = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    out.alpha_composite(disc)
    out.alpha_composite(layer)
    return out


# ---------------------------------------------------------------------------
# right-hand controls
# ---------------------------------------------------------------------------
def controls_patch(theme, h, paused, elapsed, agent=False):
    s = theme.s
    zone = theme.ctrl_zone
    h = max(1, int(h))
    cy = h / 2.0
    layer = Image.new("RGBA", (zone, h), (0, 0, 0, 0))

    stop_cx = zone - theme.stop_from_right
    glow_d = int(theme.stop_r * 3.8)
    glow = radial_glow(glow_d, (255, 68, 62), 130, 2.2)
    layer.alpha_composite(glow, (int(stop_cx - glow_d / 2),
                                 int(cy - glow_d / 2 + 2 * s)))

    ss = 2
    up = Image.new("RGBA", (zone * ss, h * ss), (0, 0, 0, 0))
    d = ImageDraw.Draw(up)

    if agent:
        # a quiet sparkle where the timer chip normally sits
        sx, sy = (zone - theme.timer_from_right) * ss, cy * ss
        r1, r2 = 6.2 * s * ss, 1.8 * s * ss
        d.polygon([(sx, sy - r1), (sx + r2, sy - r2), (sx + r1, sy),
                   (sx + r2, sy + r2), (sx, sy + r1), (sx - r2, sy + r2),
                   (sx - r1, sy), (sx - r2, sy - r2)],
                  fill=(148, 200, 255, 235))
    else:
        # timer chip
        tcx = zone - theme.timer_from_right
        tw, th = theme.timer_w, theme.timer_h
        d.rounded_rectangle(((tcx - tw / 2) * ss, (cy - th / 2) * ss,
                             (tcx + tw / 2) * ss, (cy + th / 2) * ss),
                            radius=(th / 2) * ss, fill=(255, 255, 255, 36))

        # divider
        dx = zone - theme.divider_from_right
        dw = max(1, int(0.95 * s * ss))
        d.rounded_rectangle((dx * ss - dw / 2, (cy - theme.divider_h / 2) * ss,
                             dx * ss + dw / 2, (cy + theme.divider_h / 2) * ss),
                            radius=dw, fill=(255, 255, 255, 78))

        # pause / play
        pcx = zone - theme.pause_from_right
        ink = (236, 241, 252, 240)
        if paused:
            pts = [(pcx - 3.6 * s, cy - 6.2 * s), (pcx + 6.0 * s, cy),
                   (pcx - 3.6 * s, cy + 6.2 * s)]
            pts = [(x * ss, y * ss) for x, y in pts]
            d.polygon(pts, fill=ink)
        else:
            bw = 3.1 * s
            bh = 10.8 * s
            gap = 2.8 * s
            for off in (-gap / 2 - bw / 2, gap / 2 + bw / 2):
                d.rounded_rectangle(((pcx + off - bw / 2) * ss,
                                     (cy - bh / 2) * ss,
                                     (pcx + off + bw / 2) * ss,
                                     (cy + bh / 2) * ss),
                                    radius=(bw / 2) * ss, fill=ink)

    layer.alpha_composite(up.resize((zone, h), Image.LANCZOS))

    # stop button
    sr = int(theme.stop_r)
    dd = sr * 2
    core = linear_rgba((dd, dd), (255, 113, 106, 255), (242, 62, 56, 255))
    core.putalpha(circle_mask(dd, 4))
    hi = radial_glow(int(dd * 0.72), (255, 255, 255), 30, 2.2)
    core.alpha_composite(hi, (int(dd * 0.14), int(dd * 0.10)))
    layer.alpha_composite(core, (int(stop_cx - sr), int(cy - sr)))
    rim = Image.new("RGBA", (dd * 2, dd * 2), (0, 0, 0, 0))
    ImageDraw.Draw(rim).ellipse((3, 3, dd * 2 - 4, dd * 2 - 4),
                                outline=(188, 39, 36, 55), width=2)
    layer.alpha_composite(rim.resize((dd, dd), Image.LANCZOS),
                          (int(stop_cx - sr), int(cy - sr)))
    sq = int(9.4 * s)
    sqm = rounded_mask(sq, sq, 2.2 * s, 4)
    square = Image.new("RGBA", (sq, sq), (255, 255, 255, 250))
    square.putalpha(sqm)
    layer.alpha_composite(square, (int(stop_cx - sq / 2), int(cy - sq / 2)))

    if not agent:
        # timer caption
        ImageDraw.Draw(layer).text(
            (zone - theme.timer_from_right, cy + 0.8 * s), elapsed,
            font=theme.timer_font, fill=(222, 229, 244, 245), anchor="mm")
    return layer


# ---------------------------------------------------------------------------
# scene renderer
# ---------------------------------------------------------------------------
class Renderer:
    def __init__(self, theme):
        self.t = theme
        self._mask_cache = {}
        self._border_cache = {}
        self._glass_cache = {}
        self._shadow_cache = {}
        self._pill_mask_cache = {}

    def _mask(self, w, h):
        key = (w, h)
        if key not in self._mask_cache:
            self._mask_cache[key] = rounded_mask(w, h, min(w, h) / 2.0, 2)
            if len(self._mask_cache) > 8:
                self._mask_cache.pop(next(iter(self._mask_cache)))
        return self._mask_cache[key]

    def _border(self, w, h):
        key = (w, h)
        if key in self._border_cache:
            return self._border_cache[key]
        t = self.t
        bw = max(2, int(1.35 * t.s + 0.5))
        ss = 2
        m = Image.new("L", (w * ss, h * ss), 0)
        d = ImageDraw.Draw(m)
        d.rounded_rectangle((bw * ss / 2, bw * ss / 2,
                             w * ss - bw * ss / 2, h * ss - bw * ss / 2),
                            radius=max(1, (h / 2.0 - bw / 2.0) * ss),
                            outline=255, width=bw * ss)
        m = m.resize((w, h), Image.LANCZOS)
        m = ImageChops.multiply(m, vgrad_alpha(w, h, 238, 150))
        img = Image.new("RGBA", (w, h), (222, 233, 255, 0))
        img.putalpha(m)
        if len(self._border_cache) > 8:
            self._border_cache.pop(next(iter(self._border_cache)))
        self._border_cache[key] = img
        return img

    def _glass(self, w, h, sx, sy, bd):
        t = self.t
        if bd is not None:
            x0 = int(round((sx - bd.x) / bd.factor))
            y0 = int(round((sy - bd.y) / bd.factor))
            x1 = int(round((sx + w - bd.x) / bd.factor))
            y1 = int(round((sy + h - bd.y) / bd.factor))
            crop = bd.image.crop((x0, y0, max(x0 + 1, x1), max(y0 + 1, y1)))
            crop = crop.resize((w, h), Image.BICUBIC)
            small = crop.resize((10, 10), Image.BOX)
            lum = float(np.asarray(small, dtype=np.float32).mean())
            alpha = 0.80 if lum > 138 else 0.665
            tint = Image.new("RGB", (w, h), (7, 15, 32))
            img = Image.blend(crop, tint, alpha).convert("RGBA")
            img = ImageEnhance.Color(img).enhance(0.88)
        else:
            img = linear_rgba((w, h), (32, 49, 86, 255), (9, 16, 31, 255))

        img.alpha_composite(linear_rgba((w, h), (60, 135, 245, 54),
                                        (60, 135, 245, 0)))
        img.alpha_composite(linear_rgba((w, h), (255, 255, 255, 12),
                                        (255, 255, 255, 0)))
        img.alpha_composite(linear_rgba((w, h), (0, 0, 0, 0), (0, 0, 0, 24)))
        mask = self._mask(w, h)
        img.putalpha(ImageChops.multiply(img.getchannel("A"), mask))
        return img

    def _text_layer(self, w, h, layout, status):
        t = self.t
        s = t.s
        layer = Image.new("RGBA", (w, h), (0, 0, 0, 0))
        d = ImageDraw.Draw(layer)
        cap = t.cap_height(t.status_font)
        dot_r = 4.0 * s
        text_x = layout.text_x or t.text_x
        if layout.rtl:
            dot_cx = w - t.right_zone - dot_r
        else:
            dot_cx = text_x + dot_r
        dot_cy = layout.status_base - cap / 2.0
        glow_d = int(24 * s)
        if status == "Paused":
            dot_color = (155, 166, 188)
        elif status == "Done":
            dot_color = (128, 172, 236)
        else:
            dot_color = BLUE_DOT
        glow = radial_glow(glow_d, dot_color, 55, 2.0)
        layer.alpha_composite(glow, (int(dot_cx - glow_d / 2),
                                     int(dot_cy - glow_d / 2)))
        dot = Image.new("RGBA", (int(dot_r * 2), int(dot_r * 2)),
                        dot_color + (255,))
        dot.putalpha(circle_mask(int(dot_r * 2), 4))
        layer.alpha_composite(dot, (int(dot_cx - dot_r), int(dot_cy - dot_r)))

        if layout.rtl:
            d.text((w - t.right_zone - 16.5 * s, layout.status_base), status,
                   font=t.status_font, fill=MUTED + (255,), anchor="rs")
        else:
            d.text((text_x + 16.5 * s, layout.status_base), status,
                   font=t.status_font, fill=MUTED + (255,), anchor="ls")
        for i, line in enumerate(layout.lines):
            base = layout.text_base + i * t.line_h
            if layout.rtl:
                x = w - t.right_zone - line.width
            else:
                x = text_x
            d.text((x, base), line.display, font=layout.font,
                   fill=INK + (255,), anchor="ls")

        clip = Image.new("L", (w, h), 0)
        ImageDraw.Draw(clip).rectangle(
            (text_x - 2, 0, w - t.right_zone, h), fill=255)
        layer.putalpha(ImageChops.multiply(layer.getchannel("A"), clip))
        return layer

    def _image_layer(self, w, h, layout, image):
        box = int(layout.image_box or 0)
        if box <= 0 or image is None:
            return None
        t = self.t
        try:
            im = image.convert("RGB")
            side = min(im.width, im.height)
            left = (im.width - side) // 2
            top = (im.height - side) // 2
            im = im.crop((left, top, left + side, top + side))
            im = im.resize((box * 2, box * 2), Image.LANCZOS)
            im = im.resize((box, box), Image.LANCZOS).convert("RGBA")
        except Exception:
            return None
        radius = max(1, int(t.px(IMG_RADIUS)))
        mask = rounded_mask(box, box, radius, 4)
        im.putalpha(mask)

        layer = Image.new("RGBA", (w, h), (0, 0, 0, 0))
        x = t.text_x
        y = int((h - box) / 2)
        shadow = Image.new("RGBA", (box, box), (0, 0, 0, 0))
        shadow.putalpha(mask.point(lambda v: int(v * 0.45)))
        shadow = shadow.filter(ImageFilter.GaussianBlur(3.0 * t.s))
        layer.alpha_composite(shadow, (x, y + int(2 * t.s)))
        layer.alpha_composite(im, (x, y))
        rim = Image.new("RGBA", (box, box), (0, 0, 0, 0))
        ImageDraw.Draw(rim).rounded_rectangle(
            (0, 0, box - 1, box - 1), radius=radius,
            outline=(255, 255, 255, 86), width=max(1, int(t.s)))
        rim.putalpha(ImageChops.multiply(rim.getchannel("A"), mask))
        layer.alpha_composite(rim, (x, y))
        return layer

    def build(self, layout, w, h, status, paused, elapsed, backdrop,
              win_x, win_y, agent=False, image=None):
        t = self.t
        s = t.s
        pad = t.pad
        w, h = max(1, int(w)), max(1, int(h))
        ww, wh = w + 2 * pad, h + 2 * pad

        shadow = self._shadow_cache.get((w, h))
        if shadow is None:
            hw, hh = max(1, ww // 2), max(1, wh // 2)
            sm = Image.new("L", (hw, hh), 0)
            ImageDraw.Draw(sm).rounded_rectangle(
                (pad / 2, pad / 2 + 3 * s, (pad + w) / 2,
                 (pad + h) / 2 + 3 * s),
                radius=min(w, h) / 4.0, fill=255)
            sm = sm.filter(ImageFilter.GaussianBlur(6.0 * s))
            sm = sm.point(lambda v: int(v * 0.46))
            shadow = Image.new("RGBA", (ww, wh), (0, 0, 0, 0))
            shadow.putalpha(sm.resize((ww, wh), Image.BICUBIC))
            self._shadow_cache[(w, h)] = shadow
            if len(self._shadow_cache) > 6:
                self._shadow_cache.pop(next(iter(self._shadow_cache)))

        if isinstance(backdrop, Image.Image):
            backdrop = Backdrop(backdrop, 0, 0, 1.0)
        gkey = (w, h, win_x, win_y, id(backdrop.image) if backdrop else 0)
        glass = self._glass_cache.get(gkey)
        if glass is None:
            glass = self._glass(w, h, win_x + pad, win_y + pad, backdrop)
            self._glass_cache[gkey] = glass
            if len(self._glass_cache) > 6:
                self._glass_cache.pop(next(iter(self._glass_cache)))
        border = self._border(w, h)
        picture = self._image_layer(w, h, layout, image)
        text = self._text_layer(w, h, layout, status)
        ctrl = controls_patch(t, h, paused, elapsed, agent)

        content = Image.new("RGBA", (w, h), (0, 0, 0, 0))
        content.alpha_composite(glass)
        content.alpha_composite(border)
        if picture is not None:
            content.alpha_composite(picture)
        content.alpha_composite(text)
        content.alpha_composite(ctrl, (int(w - t.ctrl_zone), 0))

        out = Image.new("RGBA", (ww, wh), (0, 0, 0, 0))
        out.alpha_composite(shadow)
        out.alpha_composite(content, (pad, pad))
        return out

    def compose(self, base, layout, cur_w, cur_h, state, phase,
                agent=False):
        t = self.t
        patch = mic_patch(t, state, phase, agent)
        cx = t.pad + t.mic_cx
        cy = t.pad + cur_h / 2.0
        layer = Image.new("RGBA", base.size, (0, 0, 0, 0))
        layer.alpha_composite(patch, (int(cx - patch.width / 2),
                                      int(cy - patch.height / 2)))
        key = (cur_w, cur_h)
        mask = self._pill_mask_cache.get(key)
        if mask is None:
            mask = Image.new("L", base.size, 0)
            mask.paste(self._mask(int(cur_w), int(cur_h)), (t.pad, t.pad))
            self._pill_mask_cache[key] = mask
            if len(self._pill_mask_cache) > 6:
                self._pill_mask_cache.pop(next(iter(self._pill_mask_cache)))
        layer.putalpha(ImageChops.multiply(layer.getchannel("A"), mask))
        img = base.copy()
        img.alpha_composite(layer)
        return img


# ---------------------------------------------------------------------------
# native layered window
# ---------------------------------------------------------------------------
import ctypes
import queue
import sys
from ctypes import wintypes as wt

WM_APP = 0x8000
WM_TIMER = 0x0113
WM_MOUSEMOVE = 0x0200
WM_LBUTTONDOWN = 0x0201
WM_LBUTTONUP = 0x0202
WM_MOUSEACTIVATE = 0x0021
WM_NCHITTEST = 0x0084
WM_DESTROY = 0x0002
WM_DPICHANGED = 0x02E0
WM_KILLFOCUS = 0x0008
HTTRANSPARENT = -1
HTCLIENT = 1
MA_NOACTIVATE = 3

SW_HIDE = 0
SW_SHOWNOACTIVATE = 4
HWND_TOPMOST = -1
SWP_NOSIZE = 0x0001
SWP_NOMOVE = 0x0002
SWP_NOACTIVATE = 0x0010
ULW_ALPHA = 0x00000002
AC_SRC_OVER = 0
AC_SRC_ALPHA = 1
DIB_RGB_COLORS = 0
GWL_EXSTYLE = -20
WS_EX_LAYERED = 0x00080000
WS_EX_NOACTIVATE = 0x08000000
WS_EX_TOOLWINDOW = 0x00000080
WS_EX_TOPMOST = 0x00000008
WS_POPUP = 0x80000000
CS_HREDRAW = 0x0002
CS_VREDRAW = 0x0001
IDC_ARROW = 32512
TIMER_ID = 7

user32 = ctypes.WinDLL("user32", use_last_error=True)
gdi32 = ctypes.WinDLL("gdi32", use_last_error=True)
kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)

WNDPROC = ctypes.WINFUNCTYPE(ctypes.c_ssize_t, wt.HWND, wt.UINT,
                             wt.WPARAM, wt.LPARAM)


class WNDCLASSW(ctypes.Structure):
    _fields_ = [("style", wt.UINT), ("lpfnWndProc", WNDPROC),
                ("cbClsExtra", ctypes.c_int), ("cbWndExtra", ctypes.c_int),
                ("hInstance", wt.HINSTANCE), ("hIcon", wt.HICON),
                ("hCursor", wt.HANDLE), ("hbrBackground", wt.HBRUSH),
                ("lpszMenuName", wt.LPCWSTR), ("lpszClassName", wt.LPCWSTR)]


class BITMAPINFOHEADER(ctypes.Structure):
    _fields_ = [("biSize", wt.DWORD), ("biWidth", wt.LONG),
                ("biHeight", wt.LONG), ("biPlanes", wt.WORD),
                ("biBitCount", wt.WORD), ("biCompression", wt.DWORD),
                ("biSizeImage", wt.DWORD), ("biXPelsPerMeter", wt.LONG),
                ("biYPelsPerMeter", wt.LONG), ("biClrUsed", wt.DWORD),
                ("biClrImportant", wt.DWORD)]


class BITMAPINFO(ctypes.Structure):
    _fields_ = [("bmiHeader", BITMAPINFOHEADER), ("bmiColors", wt.DWORD * 3)]


class BLENDFUNCTION(ctypes.Structure):
    _fields_ = [("BlendOp", ctypes.c_ubyte), ("BlendFlags", ctypes.c_ubyte),
                ("SourceConstantAlpha", ctypes.c_ubyte),
                ("AlphaFormat", ctypes.c_ubyte)]


user32.GetDC.argtypes = [wt.HWND]
user32.GetDC.restype = wt.HDC
user32.ReleaseDC.argtypes = [wt.HWND, wt.HDC]
user32.ShowWindow.argtypes = [wt.HWND, ctypes.c_int]
user32.SetCapture.argtypes = [wt.HWND]
user32.SetCapture.restype = wt.HWND
user32.ReleaseCapture.argtypes = []
user32.ScreenToClient.argtypes = [wt.HWND, ctypes.POINTER(wt.POINT)]
user32.TranslateMessage.argtypes = [ctypes.POINTER(wt.MSG)]
user32.DispatchMessageW.argtypes = [ctypes.POINTER(wt.MSG)]
user32.DispatchMessageW.restype = ctypes.c_ssize_t
user32.PostQuitMessage.argtypes = [ctypes.c_int]
user32.LoadCursorW.argtypes = [wt.HINSTANCE, ctypes.c_void_p]
user32.LoadCursorW.restype = wt.HANDLE
user32.CreateWindowExW.argtypes = [
    wt.DWORD, wt.LPCWSTR, wt.LPCWSTR, wt.DWORD,
    ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int,
    wt.HWND, wt.HMENU, wt.HINSTANCE, wt.LPVOID]
user32.UpdateLayeredWindow.argtypes = [
    wt.HWND, wt.HDC, ctypes.POINTER(wt.POINT), ctypes.POINTER(wt.SIZE),
    wt.HDC, ctypes.POINTER(wt.POINT), wt.COLORREF,
    ctypes.POINTER(BLENDFUNCTION), wt.DWORD]
user32.UpdateLayeredWindow.restype = wt.BOOL
user32.CreateWindowExW.restype = wt.HWND
user32.DefWindowProcW.restype = ctypes.c_ssize_t
user32.DefWindowProcW.argtypes = [wt.HWND, wt.UINT, wt.WPARAM, wt.LPARAM]
user32.RegisterClassW.argtypes = [ctypes.POINTER(WNDCLASSW)]
user32.SetWindowLongPtrW.argtypes = [wt.HWND, ctypes.c_int, ctypes.c_void_p]
user32.SetWindowLongPtrW.restype = ctypes.c_void_p
user32.GetWindowLongPtrW.argtypes = [wt.HWND, ctypes.c_int]
user32.GetWindowLongPtrW.restype = ctypes.c_void_p
user32.GetMessageW.argtypes = [ctypes.POINTER(wt.MSG), wt.HWND, wt.UINT, wt.UINT]
user32.GetMessageW.restype = wt.BOOL
user32.PostMessageW.argtypes = [wt.HWND, wt.UINT, wt.WPARAM, wt.LPARAM]
user32.SetTimer.restype = ctypes.c_size_t
user32.SetTimer.argtypes = [wt.HWND, ctypes.c_size_t, wt.UINT, ctypes.c_void_p]
user32.KillTimer.argtypes = [wt.HWND, ctypes.c_size_t]
user32.PostMessageW.restype = wt.BOOL
kernel32.GetModuleHandleW.argtypes = [wt.LPCWSTR]
kernel32.GetModuleHandleW.restype = wt.HMODULE
user32.SetWindowPos.argtypes = [wt.HWND, wt.HWND, ctypes.c_int, ctypes.c_int,
                                ctypes.c_int, ctypes.c_int, wt.UINT]
user32.GetCursorPos.argtypes = [ctypes.POINTER(wt.POINT)]
user32.GetSystemMetrics.restype = ctypes.c_int
gdi32.CreateDIBSection.restype = wt.HBITMAP
gdi32.CreateDIBSection.argtypes = [wt.HDC, ctypes.POINTER(BITMAPINFO),
                                   wt.UINT, ctypes.POINTER(ctypes.c_void_p),
                                   wt.HANDLE, wt.DWORD]
gdi32.CreateCompatibleDC.restype = wt.HDC
gdi32.CreateCompatibleDC.argtypes = [wt.HDC]
gdi32.SelectObject.restype = wt.HGDIOBJ
gdi32.SelectObject.argtypes = [wt.HDC, wt.HGDIOBJ]
gdi32.DeleteObject.argtypes = [wt.HGDIOBJ]
gdi32.DeleteDC.argtypes = [wt.HDC]


def enable_dpi_awareness():
    try:
        if user32.SetProcessDpiAwarenessContext(ctypes.c_void_p(-4)):
            return
    except Exception:
        pass
    try:
        ctypes.windll.shcore.SetProcessDpiAwareness(2)
    except Exception:
        pass


def system_scale():
    try:
        user32.GetDpiForSystem.restype = wt.UINT
        return user32.GetDpiForSystem() / 96.0
    except Exception:
        return 1.0


def ease_out(t):
    return 1.0 - (1.0 - t) ** 3


# ---------------------------------------------------------------------------
# the popup
# ---------------------------------------------------------------------------
class GlassPopup:
    """Per-pixel-alpha layered pill window with a native message loop."""

    CLASS = "SiriGlassPill"

    def __init__(self, on_toggle=None, on_stop=None):
        enable_dpi_awareness()
        self.on_toggle = on_toggle
        self.on_stop = on_stop
        self.screen_w = user32.GetSystemMetrics(0)
        self.screen_h = user32.GetSystemMetrics(1)
        self.scale = system_scale()
        self.theme = Theme(self.scale)
        self.theme.max_w = int(min(MAX_W * self.scale,
                                   self.screen_w - 80 * self.scale))
        self.renderer = Renderer(self.theme)

        self.commands = queue.Queue()
        self.text = ""
        self.image = None
        self.status = "Listening..."
        self.paused = False
        self.state = "listening"
        self.mode = "hidden"
        self.max_lines = None
        self.keep_start = False
        self.agent_mode = False
        self.started = 0.0
        self.hide_at = None
        self.layout = None
        self.base = None
        self.backdrop = None
        self.win_x = 0
        self.win_y = 0
        self.ww = 1
        self.wh = 1
        self._dib = None
        self._dib_bits = None
        self._dib_size = (0, 0)
        self._memdc = gdi32.CreateCompatibleDC(None)
        self._screen_dc = user32.GetDC(None)
        self._press = None
        self._anim = None
        self._last_mic = 0.0
        self._last_sec = -1
        self._proc = WNDPROC(self._wndproc)
        self._hwnd = self._create_window()

    # -- window -----------------------------------------------------------
    def _create_window(self):
        hinst = kernel32.GetModuleHandleW(None)
        wc = WNDCLASSW()
        wc.style = CS_HREDRAW | CS_VREDRAW
        wc.lpfnWndProc = self._proc
        wc.hInstance = hinst
        wc.hCursor = user32.LoadCursorW(None, IDC_ARROW)
        wc.lpszClassName = self.CLASS
        if not user32.RegisterClassW(ctypes.byref(wc)):
            err = ctypes.get_last_error()
            if err not in (1410,):  # class already registered
                raise ctypes.WinError(err)
        ex = (WS_EX_LAYERED | WS_EX_NOACTIVATE | WS_EX_TOOLWINDOW |
              WS_EX_TOPMOST)
        hwnd = user32.CreateWindowExW(
            ex, self.CLASS, "Siri", WS_POPUP, 0, 0, 10, 10,
            None, None, hinst, None)
        if not hwnd:
            raise ctypes.WinError(ctypes.get_last_error())
        user32.SetWindowLongPtrW(hwnd, -21, ctypes.c_void_p(id(self)))
        return hwnd

    def _wndproc(self, hwnd, msg, wparam, lparam):
        self_ptr = user32.GetWindowLongPtrW(hwnd, -21)
        obj = ctypes.cast(self_ptr, ctypes.py_object).value if self_ptr else None
        if obj is None:
            return user32.DefWindowProcW(hwnd, msg, wparam, lparam)
        return obj._handle(hwnd, msg, wparam, lparam)

    def _handle(self, hwnd, msg, wparam, lparam):
        if msg == WM_TIMER:
            self._tick()
            return 0
        if msg == WM_APP + 1:
            self._tick()
            return 0
        if msg == WM_MOUSEACTIVATE:
            return MA_NOACTIVATE
        if msg == WM_NCHITTEST:
            x = ctypes.c_short(lparam & 0xFFFF).value
            y = ctypes.c_short((lparam >> 16) & 0xFFFF).value
            pt = wt.POINT(x, y)
            user32.ScreenToClient(hwnd, ctypes.byref(pt))
            if self._in_pill(pt.x, pt.y):
                return HTCLIENT
            return HTTRANSPARENT
        if msg == WM_LBUTTONDOWN:
            self._on_down()
            return 0
        if msg == WM_LBUTTONUP:
            self._on_up()
            return 0
        if msg == WM_DESTROY:
            user32.PostQuitMessage(0)
            return 0
        return user32.DefWindowProcW(hwnd, msg, wparam, lparam)

    # -- geometry ---------------------------------------------------------
    def _in_pill(self, x, y):
        t = self.theme
        return (t.pad <= x <= t.pad + self.layout.w and
                t.pad <= y <= t.pad + self.layout.h) if self.layout else False

    def _hit_control(self, sx, sy):
        t = self.theme
        if self.layout is None:
            return None
        cy = t.pad + self.layout.h / 2.0
        stop_cx = t.pad + self.layout.w - t.stop_from_right
        if (sx - stop_cx) ** 2 + (sy - cy) ** 2 <= (t.stop_r + 8 * t.s) ** 2:
            return "stop"
        pause_cx = t.pad + self.layout.w - t.pause_from_right
        if (abs(sx - pause_cx) <= 20 * t.s and abs(sy - cy) <= 20 * t.s):
            return "pause"
        return None

    def _on_down(self):
        pt = wt.POINT()
        user32.GetCursorPos(ctypes.byref(pt))
        hit = self._hit_control(pt.x - self.win_x, pt.y - self.win_y)
        if hit is None:
            return
        self._press = hit
        user32.SetCapture(self._hwnd)

    def _on_up(self):
        press, self._press = self._press, None
        if press is None:
            return
        user32.ReleaseCapture()
        pt = wt.POINT()
        user32.GetCursorPos(ctypes.byref(pt))
        if self._hit_control(pt.x - self.win_x, pt.y - self.win_y) != press:
            return
        if press == "stop" and self.on_stop:
            threading.Thread(target=self.on_stop, daemon=True).start()
        elif press == "pause" and self.on_toggle:
            threading.Thread(target=self.on_toggle, daemon=True).start()

    # -- placement --------------------------------------------------------
    def _target_y(self):
        return self.theme.top_margin - self.theme.pad

    def _center_x(self):
        return (self.screen_w - self.ww) // 2

    # -- backdrop ---------------------------------------------------------
    def _capture(self):
        t = self.theme
        try:
            img = ImageGrab.grab().convert("RGB")
        except Exception:
            return None
        factor = max(2.0, round(3.0 * t.s))
        small = img.resize((max(1, int(img.width / factor)),
                            max(1, int(img.height / factor))), Image.BOX)
        small = small.filter(ImageFilter.GaussianBlur(3.2))
        return Backdrop(small, 0, 0, factor)

    # -- layers -----------------------------------------------------------
    def _prepare_layer(self, w, h):
        if self._dib is not None and self._dib_size == (w, h):
            return
        if self._memdc:
            gdi32.DeleteDC(self._memdc)
        if self._dib:
            gdi32.DeleteObject(self._dib)
        self._memdc = gdi32.CreateCompatibleDC(self._screen_dc)
        bmi = BITMAPINFO()
        bmi.bmiHeader.biSize = ctypes.sizeof(BITMAPINFOHEADER)
        bmi.bmiHeader.biWidth = w
        bmi.bmiHeader.biHeight = -h
        bmi.bmiHeader.biPlanes = 1
        bmi.bmiHeader.biBitCount = 32
        bmi.bmiHeader.biCompression = 0
        bits = ctypes.c_void_p()
        self._dib = gdi32.CreateDIBSection(
            self._screen_dc, ctypes.byref(bmi), DIB_RGB_COLORS,
            ctypes.byref(bits), None, 0)
        self._dib_bits = bits
        self._dib_size = (w, h)
        gdi32.SelectObject(self._memdc, self._dib)

    def _push(self, img):
        w, h = img.size
        self._prepare_layer(w, h)
        arr = np.asarray(img.convert("RGBA"), dtype=np.uint16)
        alpha = arr[:, :, 3]
        out = np.empty((h, w, 4), dtype=np.uint8)
        out[:, :, 0] = (arr[:, :, 2] * alpha) // 255
        out[:, :, 1] = (arr[:, :, 1] * alpha) // 255
        out[:, :, 2] = (arr[:, :, 0] * alpha) // 255
        out[:, :, 3] = alpha
        ctypes.memmove(self._dib_bits, out.ctypes.data, out.nbytes)
        dst = wt.POINT(self.win_x, self.win_y)
        size = wt.SIZE(w, h)
        src = wt.POINT(0, 0)
        blend = BLENDFUNCTION(AC_SRC_OVER, 0, 255, AC_SRC_ALPHA)
        user32.UpdateLayeredWindow(
            self._hwnd, self._screen_dc, ctypes.byref(dst),
            ctypes.byref(size), self._memdc, ctypes.byref(src), 0,
            ctypes.byref(blend), ULW_ALPHA)
        self._ww, self._wh = w, h
        self.pill_x = self.win_x + self.theme.pad
        self.pill_y = self.win_y + self.theme.pad

    def _scaled(self, img, scale, alpha=1.0, anchor="center"):
        w, h = img.size
        nw = max(1, int(round(w * scale)))
        nh = max(1, int(round(h * scale)))
        if (nw, nh) != (w, h):
            small = img.resize((nw, nh), Image.LANCZOS)
        else:
            small = img
        if alpha < 1.0:
            r, g, b, a = small.split()
            a = a.point(lambda v: int(v * alpha))
            small = Image.merge("RGBA", (r, g, b, a))
        if (nw, nh) == (w, h):
            return small
        canvas = Image.new("RGBA", (w, h), (0, 0, 0, 0))
        y = 0 if anchor == "top" else (h - nh) // 2
        canvas.alpha_composite(small, ((w - nw) // 2, y))
        return canvas

    # -- state ------------------------------------------------------------
    def _elapsed_text(self):
        return f"{self.elapsed_sec // 60:02d}:{self.elapsed_sec % 60:02d}"

    def _rebuild(self):
        t = self.theme
        pad = t.pad
        self.layout = t.layout(self.text, self.status, max_w=t.max_w,
                               max_lines=self.max_lines,
                               keep_start=self.keep_start,
                               image=self.image is not None)
        self.ww = self.layout.w + 2 * pad
        self.wh = self.layout.h + 2 * pad
        self.win_x = self._center_x()
        self.win_y = self._target_y()
        self.base = self.renderer.build(
            self.layout, self.layout.w, self.layout.h, self.status,
            self.paused, self._elapsed_text(), self.backdrop,
            self.win_x, self.win_y, self.agent_mode, self.image)

    def _flow_frame(self, now):
        state = ("paused" if self.paused else
                 "done" if self.state == "done" else "listening")
        phase = ((now - self.started) * 0.5) % 1.0
        return self.renderer.compose(
            self.base, self.layout, self.layout.w, self.layout.h, state, phase,
            self.agent_mode)

    def _render_now(self):
        if self.base is None or self.layout is None:
            return
        self._push(self._flow_frame(time.monotonic()))

    # -- commands ---------------------------------------------------------
    def _wake(self):
        if self._hwnd:
            user32.PostMessageW(self._hwnd, WM_APP + 1, 0, 0)

    def show(self):
        self.commands.put(("show", None))
        self._wake()

    def text_update(self, value, status=None):
        self.commands.put(("text", (value, status)))
        self._wake()

    def agent_show(self, status="Thinking…", text="", max_lines=10):
        self.commands.put(("agent_show", (status, text, max_lines)))
        self._wake()

    def agent_update(self, text, status="Working…", max_lines=10):
        self.commands.put(("agent_text", (text, status, max_lines)))
        self._wake()

    def agent_finish(self, text, status="Done", hold=None, max_lines=10,
                     image=None):
        self.commands.put(
            ("agent_done", (text, status, hold, max_lines, image)))
        self._wake()

    def confirm(self, prompt, hint="Enter / Esc"):
        self.commands.put(("confirm", (prompt, hint)))
        self._wake()

    def set_paused(self, value):
        self.commands.put(("pause" if value else "resume", None))
        self._wake()

    def done(self):
        self.commands.put(("done", None))
        self._wake()

    def hide(self):
        self.commands.put(("hide", None))
        self._wake()

    def _drain(self):
        text = None
        while True:
            try:
                cmd, value = self.commands.get_nowait()
            except queue.Empty:
                break
            if cmd == "show":
                self._do_show()
            elif cmd == "text":
                text = value
            elif cmd == "agent_show":
                self._do_agent_show(*value)
            elif cmd == "agent_text":
                self._do_agent_text(*value)
            elif cmd == "agent_done":
                self._do_agent_answer(*value)
            elif cmd == "confirm":
                self._do_confirm(*value)
            elif cmd == "pause":
                self._do_pause(True)
            elif cmd == "resume":
                self._do_pause(False)
            elif cmd == "done":
                self._do_done()
            elif cmd == "hide":
                self._do_close()
        if text is not None and self.mode in ("open", "opening"):
            self._do_text(*text)

    def _do_show(self):
        self.agent_mode = False
        self.keep_start = False
        self._open("Listening...", "", "listening", None)

    def _open(self, status, text, state, max_lines):
        """Show the pill from the top edge and start the slide-down."""
        now = time.monotonic()
        self.text = text
        self.image = None
        self.status = status
        self.paused = False
        self.state = state
        self.max_lines = max_lines
        self.started = now
        self.elapsed_sec = 0
        self.hide_at = None
        self._last_sec = 0
        self.layout = self.theme.layout(text, status, max_w=self.theme.max_w,
                                        max_lines=max_lines,
                                        keep_start=self.keep_start)
        self.ww = self.layout.w + 2 * self.theme.pad
        self.wh = self.layout.h + 2 * self.theme.pad
        self.win_x = self._center_x()
        self.win_y = self._target_y()
        self.backdrop = self._capture()
        self.renderer._glass_cache.clear()
        self._rebuild()
        self.win_y = -self.wh - 8
        state_name = ("paused" if self.paused else
                      "done" if self.state == "done" else "listening")
        self._push(self.renderer.compose(
            self.base, self.layout, self.layout.w, self.layout.h,
            state_name, 0.0, self.agent_mode))
        # Re-enter the topmost band on every show. Some apps (and another
        # topmost window) can otherwise end up above the hidden pill.
        user32.SetWindowPos(
            self._hwnd, wt.HWND(-1), 0, 0, 0, 0,
            SWP_NOMOVE | SWP_NOSIZE | SWP_NOACTIVATE)
        user32.ShowWindow(self._hwnd, SW_SHOWNOACTIVATE)
        self.mode = "opening"
        self._anim = ("open", now, 0.28)
        self._last_mic = now

    def _do_text(self, value, status=None):
        value = value or ""
        old_status = self.status
        if status is not None:
            self.status = status
        if value == self.text and self.status == old_status:
            return
        old_w, old_h = self.ww, self.wh
        self.text = value
        self.backdrop = self.backdrop or self._capture()
        self._rebuild()
        if (self.ww, self.wh) != (old_w, old_h) and self.mode == "open":
            ratio = min(1.0, min(old_w / self.ww, old_h / self.wh))
            self._resize_from = ratio
            self._anim = ("resize", time.monotonic(), 0.13)
        elif self.mode == "open":
            self._render_now()

    # -- agent card -------------------------------------------------------
    def _do_agent_show(self, status="Thinking…", text="", max_lines=10):
        self.agent_mode = True
        self.keep_start = True
        self.paused = False
        self.state = "done"
        self.hide_at = None
        self.image = None
        if self.mode in ("hidden", "closing"):
            self._open(status, text, "done", max_lines)
            return
        self.status = status
        self.text = text or ""
        self.max_lines = max_lines
        self.elapsed_sec = 0
        self._last_sec = 0
        self._rebuild()
        self._render_now()

    def _do_agent_text(self, text, status="Working…", max_lines=10,
                       image=None):
        if self.mode in ("hidden", "closing"):
            self._do_agent_show(status, text, max_lines)
            self.image = image
            self._rebuild()
            self._render_now()
            return
        self.agent_mode = True
        self.keep_start = True
        if ((text or "") == self.text and status == self.status
                and image is self.image):
            return
        self.text = text or ""
        self.image = image
        self.status = status
        self.max_lines = max_lines
        self._rebuild()
        self._render_now()

    def _do_agent_answer(self, text, status="Done", hold=None, max_lines=10,
                         image=None):
        self._do_agent_text(text, status, max_lines, image)
        hold = 9.0 if hold is None else float(hold)
        self.hide_at = None if hold <= 0 else time.monotonic() + hold

    def _do_confirm(self, prompt, hint="Enter / Esc"):
        self._do_agent_text(prompt, hint, self.max_lines or 10)
        self.hide_at = None

    def _do_pause(self, value):
        if self.mode in ("hidden", "closing"):
            return
        self.paused = bool(value)
        self.state = "paused" if self.paused else "listening"
        self.status = "Paused" if self.paused else "Listening..."
        self._rebuild()
        self._render_now()

    def _do_done(self):
        if self.mode in ("hidden", "closing"):
            return
        self.state = "done"
        self.status = "Done"
        self.paused = False
        self.hide_at = time.monotonic() + 1.15
        self._rebuild()
        self._render_now()

    def _do_close(self):
        if self.mode in ("hidden", "closing"):
            return
        self.mode = "closing"
        self._anim = ("close", time.monotonic(), 0.22)

    def _finish_hide(self):
        user32.ShowWindow(self._hwnd, SW_HIDE)
        self.mode = "hidden"
        self._anim = None
        self.hide_at = None
        self.backdrop = None

    # -- frame loop -------------------------------------------------------
    def _tick(self):
        self._drain()
        if self.mode == "hidden":
            return
        now = time.monotonic()
        if self.state in ("listening", "paused") and self.mode == "open":
            sec = int(now - self.started)
            if sec != self.elapsed_sec:
                self.elapsed_sec = sec
                if sec != self._last_sec:
                    self._last_sec = sec
                    self._rebuild()
                    self._last_mic = 0.0
        if self.hide_at is not None and now >= self.hide_at:
            self.hide_at = None
            self._do_close()
            return
        if self._anim is not None:
            kind, start, dur = self._anim
            f = clamp((now - start) / dur, 0.0, 1.0)
            e = ease_out(f)
            target = self._target_y()
            frame = self._flow_frame(now)
            if kind == "open":
                self.win_y = int(round(target - (1.0 - e) *
                                       (self.wh + target + 8)))
                img = self._scaled(frame, 0.985 + 0.015 * e,
                                   min(1.0, 0.5 + 0.5 * e))
            elif kind == "close":
                self.win_y = int(round(target - e *
                                       (self.wh + target + 8)))
                img = self._scaled(frame, 1.0 - 0.02 * e, 1.0 - e, "top")
            else:
                r = self._resize_from
                img = self._scaled(frame, r + (1.0 - r) * e, 1.0, "top")
            self._push(img)
            if f >= 1.0:
                self._anim = None
                if kind == "close":
                    self._finish_hide()
                elif kind == "open":
                    self.mode = "open"
                    self._last_mic = 0.0
                else:
                    self._last_mic = 0.0
            return
        if self.mode == "open" and self.state == "listening":
            if now - self._last_mic >= 0.075:
                self._last_mic = now
                phase = ((now - self.started) * 0.5) % 1.0
                self._push(self.renderer.compose(
                    self.base, self.layout, self.layout.w, self.layout.h,
                    "listening", phase, self.agent_mode))

    def run(self):
        user32.SetTimer(self._hwnd, TIMER_ID, 30, None)
        msg = wt.MSG()
        while True:
            ret = user32.GetMessageW(ctypes.byref(msg), None, 0, 0)
            if ret <= 0:
                break
            user32.TranslateMessage(ctypes.byref(msg))
            user32.DispatchMessageW(ctypes.byref(msg))

# ---------------------------------------------------------------------------
# preview (development helper)
# ---------------------------------------------------------------------------
def preview():
    ref_path = BASE / "ref.jpg"
    if not ref_path.exists():
        print("preview needs ref.jpg as a backdrop")
        return
    screen = Image.open(ref_path).convert("RGB")
    clean = np.asarray(screen, dtype=np.float32).copy()
    y0, y1 = 290, 590
    top, bot = clean[y0 - 8].copy(), clean[y1 + 8].copy()
    for yy in range(y0, y1 + 1):
        t = (yy - y0) / (y1 - y0)
        clean[yy] = top * (1 - t) + bot * t
    backdrop = Image.fromarray(clean.astype(np.uint8)).filter(
        ImageFilter.GaussianBlur(17))
    scale = 196.0 / 96.0
    theme = Theme(scale)
    theme.max_w = int(500 * scale)
    renderer = Renderer(theme)
    pill_x, pill_y = 231, 328
    win_x, win_y = pill_x - theme.pad, pill_y - theme.pad

    cases = [
        ("english", "Listening...", "00:12", False,
         "This is a sample of live dictation", 0.25),
        ("empty", "Listening...", "00:00", False, "", 0.25),
        ("persian", "Listening...", "00:07", False,
         "این یک نمونه از دیکتهٔ زنده است", 0.25),
        ("paused", "Paused", "00:12", True,
         "This is a sample of live dictation", 0.25),
        ("long", "Listening...", "01:24", False,
         "سلام، این یک آزمایش از نوشتن زندهٔ فارسی است که باید در چند خط "
         "شکسته شود و اندازهٔ پاپ‌آپ را تغییر دهد تا ببینیم چطور به نظر می‌رسد.",
         0.25),
    ]
    for name, status, elapsed, paused, text, phase in cases:
        layout = theme.layout(text, status, max_w=theme.max_w)
        ww = layout.w + 2 * theme.pad
        wx = min(win_x, screen.width - ww - 8)
        wy = min(win_y, screen.height - (layout.h + 2 * theme.pad) - 8)
        base = renderer.build(layout, layout.w, layout.h, status, paused,
                              elapsed, backdrop, wx, wy)
        img = renderer.compose(
            base, layout, layout.w, layout.h,
            "paused" if paused else "listening", phase)
        canvas = backdrop.convert("RGBA")
        canvas.alpha_composite(img, (wx, wy))
        out = BASE / f"preview_{name}.png"
        canvas.convert("RGB").save(out)
        print(name, layout.w, layout.h, "->", out)


if __name__ == "__main__":
    preview()
