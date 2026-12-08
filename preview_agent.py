#!/usr/bin/env python3
"""Render agent-card previews without starting the hotkey or the model."""

from __future__ import annotations

from PIL import Image

import ui
from ui import Backdrop, Renderer, Theme


def backdrop(w, h):
    img = Image.new("RGB", (w, h))
    top = (32, 48, 82)
    bottom = (9, 15, 30)
    px = img.load()
    for y in range(h):
        k = y / max(1, h - 1)
        for x in range(w):
            wave = (x / max(1, w - 1)) * 6
            px[x, y] = (int(top[0] * (1 - k) + bottom[0] * k + wave * 0.3),
                        int(top[1] * (1 - k) + bottom[1] * k),
                        int(top[2] * (1 - k) + bottom[2] * k + wave * 0.5))
    return img


def shot(name, text, status, max_lines=10, keep_start=True, scale=1.25):
    theme = Theme(scale)
    theme.max_w = int(min(ui.MAX_W * theme.s, 1400))
    layout = theme.layout(text, status, max_w=theme.max_w,
                          max_lines=max_lines, keep_start=keep_start)
    bg = backdrop(max(900, layout.w + 2 * theme.pad + 40),
                  layout.h + 2 * theme.pad + 80)
    bd = Backdrop(bg, 0, 0, 1.0)
    renderer = Renderer(theme)
    base = renderer.build(layout, layout.w, layout.h, status, False,
                          "00:07", bd, 0, 0, agent=True)
    img = renderer.compose(base, layout, layout.w, layout.h, "done", 0.0,
                           agent=True)
    canvas = Image.new("RGBA", bg.size, (9, 15, 30, 255))
    canvas.alpha_composite(img, (0, 0))
    out = f"preview_{name}.png"
    canvas.convert("RGB").save(out)
    print(name, layout.w, layout.h, "->", out)


def hero():
    """Render the README screenshot with the card centered."""
    text = ("The file has three sections: schedule, contacts, and budget. "
            "I can read a section aloud or paste the whole text.")
    theme = Theme(1.25)
    theme.max_w = int(min(ui.MAX_W * theme.s, 1400))
    layout = theme.layout(text, "Done", max_w=theme.max_w,
                          max_lines=10, keep_start=True)
    canvas_w = 960
    canvas_h = layout.h + 2 * theme.pad + 84
    bg = backdrop(canvas_w, canvas_h)
    bd = Backdrop(bg, 0, 0, 1.0)
    renderer = Renderer(theme)
    base = renderer.build(layout, layout.w, layout.h, "Done", False,
                          "00:00", bd, 0, 0, agent=True)
    card = renderer.compose(base, layout, layout.w, layout.h, "done", 0.0,
                            agent=True)
    canvas = bg.convert("RGBA")
    x = (canvas_w - layout.w) // 2
    y = (canvas_h - layout.h) // 2
    canvas.alpha_composite(card, (x, y))
    canvas.convert("RGB").save("docs/screenshot-agent.png")
    print("hero", canvas_w, canvas_h, "-> docs/screenshot-agent.png")


if __name__ == "__main__":
    hero()
    shot("answer", "Chrome is opening. Anything else?", "Done")
    shot("thinking", "Siri, read notes.txt", "Thinking…")
    shot("confirm", "Run this command?\nipconfig", "Enter / Esc")
    shot("long", "Here is the summary you asked for: the file has three "
         "sections. The first covers the schedule, the second lists the "
         "contacts, and the third contains the budget. I can paste the whole "
         "text if you want, or read a section aloud.", "Done")
    shot("rtl", "فایل‌ها را باز کردم. هر چیز دیگری لازم داری؟", "Done")
    shot("error", "I need a brain for that. Add an API key in config.json, "
         "or run Ollama locally.", "No brain")
