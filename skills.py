#!/usr/bin/env python3
"""Local tools: apps, media, timers, clipboard, files, shell and the browser.

Every handler returns a short string that is shown in the pill and, when a
brain is configured, sent back to the model as the tool result. Handlers that
change the machine ask for confirmation through ``ctx.confirm`` first.
"""

from __future__ import annotations

import os
import re
import shutil
import subprocess
import sys
import threading
import time
import webbrowser
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Callable

import pictures
import site_api
from intent import search_url

CREATE_NO_WINDOW = 0x08000000 if os.name == "nt" else 0

APP_ALIASES = {
    "chrome": "chrome", "google chrome": "chrome", "کروم": "chrome",
    "گوگل کروم": "chrome",
    "edge": "msedge", "microsoft edge": "msedge", "اج": "msedge",
    "firefox": "firefox", "فایرفاکس": "firefox",
    "notepad": "notepad", "نوتپد": "notepad", "دفترچه یادداشت": "notepad",
    "calculator": "calc", "calc": "calc", "ماشین حساب": "calc",
    "ماشین‌حساب": "calc",
    "explorer": "explorer", "file explorer": "explorer", "files": "explorer",
    "فایل‌ها": "explorer", "فایل ها": "explorer",
    "settings": "ms-settings:", "تنظیمات": "ms-settings:",
    "terminal": "wt", "windows terminal": "wt", "ترمینال": "wt",
    "cmd": "cmd", "command prompt": "cmd",
    "powershell": "powershell", "pwsh": "pwsh",
    "task manager": "taskmgr", "taskmgr": "taskmgr",
    "مدیر وظیفه": "taskmgr",
    "control panel": "control", "کنترل پنل": "control",
    "paint": "mspaint", "نقاشی": "mspaint",
    "snipping tool": "snippingtool", "عکس برداری": "snippingtool",
    "spotify": "spotify", "اسپاتیفای": "spotify",
    "telegram": "telegram", "تلگرام": "telegram",
    "whatsapp": "whatsapp", "واتساپ": "whatsapp",
    "discord": "discord", "دیسکورد": "discord",
    "vscode": "code", "vs code": "code", "visual studio code": "code",
    "word": "winword", "excel": "excel", "powerpoint": "powerpnt",
    "وورد": "winword", "اکسل": "excel", "پاورپوینت": "powerpnt",
}

MEDIA_KEYS = {
    "play_pause": "play/pause media",
    "next": "next track",
    "previous": "previous track",
    "mute": "volume mute",
    "volume_up": "volume up",
    "volume_down": "volume down",
}

SAFE_URL = re.compile(r"^https?://", re.I)
APP_NAME = re.compile(r"^[\w .+#\-]{1,60}$", re.U)


@dataclass
class Context:
    config: dict
    confirm: Callable[[str, str], bool] | None = None
    notify: Callable[[str, str], None] | None = None
    speak: Callable[[str], None] | None = None
    insert: Callable[[str], bool] | None = None
    log: Callable[[str], None] = print
    cloud: bool = False


@dataclass
class Tool:
    name: str
    description: str
    parameters: dict
    handler: Callable
    dangerous: bool = False


def _say(ctx, text):
    if ctx.speak and text:
        try:
            ctx.speak(text)
        except Exception as exc:
            ctx.log(f"tts: {exc}")


def _ask(ctx, title, detail):
    if not ctx.confirm:
        return False
    try:
        return bool(ctx.confirm(title, detail))
    except Exception as exc:
        ctx.log(f"confirm: {exc}")
        return False


# ---------------------------------------------------------------------------
# apps, URLs, media
# ---------------------------------------------------------------------------
def _clean_app_name(name):
    value = (name or "").strip().strip("\"'")
    value = re.sub(r"^(?:the|a|an)\s+", "", value, flags=re.I)
    value = re.sub(r"\s+(?:app|application|program)$", "", value, flags=re.I)
    value = re.sub(r"^(?:برنامه|اپ)\s+", "", value)
    key = re.sub(r"\s+", " ", value.lower()).replace("\u200c", "")
    for alias, target in APP_ALIASES.items():
        flat = re.sub(r"\s+", " ", alias.lower()).replace("\u200c", "")
        if flat == key:
            return target
    return value


def known_app(name):
    """True when the name maps to one of the built-in app aliases."""
    target = _clean_app_name(name)
    return bool(target) and target in frozenset(APP_ALIASES.values())


def open_app(ctx, name):
    target = _clean_app_name(name)
    if not target:
        return "ERROR: no application name was given."
    if not (APP_NAME.match(target) or target.endswith(":")):
        return f"ERROR: refusing an unsafe application name: {target!r}"
    try:
        if os.name == "nt":
            os.startfile(target)  # ShellExecute resolves App Paths and URIs
        else:
            subprocess.Popen([target], creationflags=CREATE_NO_WINDOW)
        return f"Asked Windows to open {target}."
    except FileNotFoundError:
        if os.name == "nt" and APP_NAME.match(target):
            try:
                subprocess.Popen(f'start "" "{target}"', shell=True,
                                 creationflags=CREATE_NO_WINDOW)
                return f"Asked Windows to open {target}."
            except Exception as exc:
                return f"ERROR: could not open {target}: {exc}"
        return f"ERROR: {target} is not installed or not on PATH."
    except Exception as exc:
        return f"ERROR: could not open {target}: {exc}"


def open_url(ctx, url):
    url = (url or "").strip()
    if not url:
        return "ERROR: no URL was given."
    if not SAFE_URL.match(url):
        if url.startswith("www.") or re.match(r"^[\w-]+\.[\w.-]+", url):
            url = "https://" + url
        else:
            return f"ERROR: refusing a non-http URL: {url!r}"
    try:
        webbrowser.open(url)
        return f"Opened {url} in the browser."
    except Exception as exc:
        return f"ERROR: could not open the browser: {exc}"


def web_search(ctx, query):
    query = (query or "").strip()
    if not query:
        return "ERROR: the search query is empty."
    url = search_url(query)
    try:
        webbrowser.open(url)
        return (f"Opened a web search for {query!r}. The page contents are "
                "not available to you; do not summarize results you cannot see.")
    except Exception as exc:
        return f"ERROR: could not open the browser: {exc}"


def _browser_call(ctx, action, **kwargs):
    """Call the optional Playwright worker without importing it at startup."""
    import web
    return web.call(ctx.config, ctx.log, action, **kwargs)


def browser_navigate(ctx, url):
    url = (url or "").strip()
    if not url:
        return "ERROR: no URL was given."
    try:
        return _browser_call(ctx, "navigate", url=url)
    except Exception as exc:
        return f"ERROR: {exc}"


def browser_snapshot(ctx):
    try:
        return _browser_call(ctx, "snapshot")
    except Exception as exc:
        return f"ERROR: {exc}"


def browser_click(ctx, role="", name="", selector="", nth=0):
    label = (name or selector or "that element").strip()
    try:
        import web
        risky = web.is_risky(label)
    except Exception:
        risky = False
    if risky and ctx.config.get("web", {}).get("confirm_risky", True):
        if not _ask(ctx, "Do this on the website?", f"Click: {label}"):
            return "The user declined to click that."
    try:
        return _browser_call(ctx, "click", role=role, name=name,
                             selector=selector, nth=nth)
    except Exception as exc:
        return f"ERROR: {exc}"


def browser_type(ctx, text, role="", name="", selector="", nth=0,
                 submit=False):
    label = (name or selector or role or "").strip()
    try:
        import web
        sensitive = web.is_sensitive(label) or web.is_secret_text(text)
    except Exception:
        sensitive = False
    if sensitive and ctx.config.get("web", {}).get("confirm_risky", True):
        if not _ask(ctx, "Type sensitive information?",
                    f"Field: {label or 'focused field'}"):
            return "The user declined to type that."
    try:
        return _browser_call(ctx, "type", text=text, role=role, name=name,
                             selector=selector, nth=nth, submit=submit)
    except Exception as exc:
        return f"ERROR: {exc}"


def browser_press(ctx, key):
    try:
        return _browser_call(ctx, "press", key=key)
    except Exception as exc:
        return f"ERROR: {exc}"


def browser_scroll(ctx, direction="down", pages=1):
    try:
        return _browser_call(ctx, "scroll", direction=direction, pages=pages)
    except Exception as exc:
        return f"ERROR: {exc}"


def browser_back(ctx):
    try:
        return _browser_call(ctx, "back")
    except Exception as exc:
        return f"ERROR: {exc}"


def media(ctx, action):
    key = MEDIA_KEYS.get((action or "").lower())
    if not key:
        return f"ERROR: unknown media action {action!r}."
    try:
        import keyboard
        keyboard.send(key)
        return {"play_pause": "Toggled playback.",
                "next": "Skipped to the next track.",
                "previous": "Went back a track.",
                "mute": "Toggled mute.",
                "volume_up": "Turned the volume up.",
                "volume_down": "Turned the volume down."}[action.lower()]
    except Exception as exc:
        return f"ERROR: could not send the media key: {exc}"


# ---------------------------------------------------------------------------
# timers and clipboard
# ---------------------------------------------------------------------------
TIMERS = set()


def _fire_timer(ctx, label):
    try:
        if ctx.notify:
            ctx.notify("Timer", label or "Time is up")
        _say(ctx, ("Timer finished. " + label) if label else "Timer finished.")
    except Exception as exc:
        ctx.log(f"timer: {exc}")


def set_timer(ctx, seconds, label=""):
    try:
        seconds = float(seconds)
    except Exception:
        return "ERROR: the timer length is not a number."
    seconds = max(1.0, min(seconds, 24 * 3600.0))
    label = (label or "").strip()[:80]
    timer = threading.Timer(seconds, _fire_timer, args=(ctx, label))
    timer.daemon = True
    TIMERS.add(timer)
    timer.start()
    return f"Timer set for {_duration(seconds)}" + (f" ({label})." if label else ".")


def _duration(seconds):
    seconds = int(round(seconds))
    if seconds < 60:
        return f"{seconds} second" + ("s" if seconds != 1 else "")
    if seconds < 3600:
        mins, sec = divmod(seconds, 60)
        return f"{mins} minute" + ("s" if mins != 1 else "") + \
            (f" {sec} seconds" if sec else "")
    hours, rem = divmod(seconds, 3600)
    mins = rem // 60
    return f"{hours} hour" + ("s" if hours != 1 else "") + \
        (f" {mins} minutes" if mins else "")


def clipboard(ctx, action, text=""):
    try:
        import pyperclip
    except Exception as exc:
        return f"ERROR: clipboard support is unavailable: {exc}"
    action = (action or "get").lower()
    try:
        if action == "set":
            if not text:
                return "ERROR: there is nothing to copy."
            pyperclip.copy(text)
            return "Copied to the clipboard."
        value = pyperclip.paste() or ""
        return ("The clipboard is empty." if not value
                else "Clipboard:\n" + value[:4000])
    except Exception as exc:
        return f"ERROR: clipboard failed: {exc}"


# ---------------------------------------------------------------------------
# files (sandboxed to the configured roots)
# ---------------------------------------------------------------------------
def _roots(config):
    roots = config.get("agent", {}).get("roots") or ["~"]
    out = []
    for raw in roots:
        try:
            out.append(Path(os.path.expandvars(os.path.expanduser(str(raw))))
                       .resolve())
        except Exception:
            continue
    return out or [Path.home().resolve()]


def _resolve_path(raw, config):
    raw = str(raw or "").strip().strip("\"'")
    raw = re.sub(r"^(?:the|my|a|an)\s+", "", raw, flags=re.I)
    raw = re.sub(r"^(?:file|folder|directory|پوشه|فولدر|دایرکتوری|فایل)\s+",
                 "", raw)
    raw = re.sub(r"\s+(?:file|folder|directory)$", "", raw, flags=re.I)
    raw = re.sub(r"\s+را$", "", raw)
    raw = raw.strip()
    if not raw:
        raise ValueError("empty path")
    p = Path(os.path.expandvars(os.path.expanduser(raw)))
    if not p.is_absolute():
        p = Path.home() / p
    p = p.resolve()
    roots = _roots(config)
    if not any(p == root or root in p.parents for root in roots):
        raise PermissionError(
            f"{p} is outside the allowed folders ({', '.join(map(str, roots))})")
    return p


def read_file(ctx, path):
    try:
        p = _resolve_path(path, ctx.config)
    except Exception as exc:
        return f"ERROR: {exc}"
    if not p.is_file():
        return f"ERROR: {p} is not a file."
    try:
        size = p.stat().st_size
        limit = int(ctx.config.get("agent", {}).get("max_file_chars", 12000))
        if size > 4 * 1024 * 1024:
            return f"ERROR: {p.name} is too large ({size} bytes)."
        if ctx.cloud and ctx.config.get("agent", {}).get("confirm_file_read", True):
            if not _ask(ctx, "Share this file with the brain?",
                        f"{p}\n{size} bytes"):
                return "The user declined to share that file."
        data = p.read_bytes()
        if b"\x00" in data[:2048]:
            return f"ERROR: {p.name} looks like a binary file."
        text = data.decode("utf-8", "replace")
        if len(text) > limit:
            text = text[:limit] + "\n… (truncated)"
        return f"Contents of {p}:\n{text}"
    except Exception as exc:
        return f"ERROR: could not read {p}: {exc}"


def list_dir(ctx, path="."):
    try:
        p = _resolve_path(path or ".", ctx.config)
    except Exception as exc:
        return f"ERROR: {exc}"
    if not p.is_dir():
        return f"ERROR: {p} is not a folder."
    try:
        entries = sorted(p.iterdir(), key=lambda x: (not x.is_dir(), x.name.lower()))
        lines = []
        for item in entries[:200]:
            try:
                if item.is_dir():
                    lines.append(f"{item.name}/")
                else:
                    lines.append(f"{item.name}  ({item.stat().st_size} bytes)")
            except OSError:
                lines.append(item.name)
        if not lines:
            return f"{p} is empty."
        more = f"\n… {len(entries) - 200} more" if len(entries) > 200 else ""
        return f"{p}:\n" + "\n".join(lines) + more
    except Exception as exc:
        return f"ERROR: could not list {p}: {exc}"


def write_file(ctx, path, content):
    try:
        p = _resolve_path(path, ctx.config)
    except Exception as exc:
        return f"ERROR: {exc}"
    content = content if isinstance(content, str) else str(content)
    if ctx.config.get("agent", {}).get("confirm_write", True):
        if not _ask(ctx, "Write this file?",
                    f"{p}\n{len(content)} characters"):
            return "The user declined to write that file."
    try:
        p.parent.mkdir(parents=True, exist_ok=True)
        backup = ""
        if p.exists():
            bak = p.with_name(p.name + ".bak")
            try:
                shutil.copy2(p, bak)
                backup = f" A backup was saved as {bak.name}."
            except Exception:
                pass
        p.write_text(content, encoding="utf-8")
        return f"Wrote {len(content)} characters to {p}.{backup}"
    except Exception as exc:
        return f"ERROR: could not write {p}: {exc}"


def open_path(ctx, path):
    try:
        p = _resolve_path(path, ctx.config)
    except Exception as exc:
        return f"ERROR: {exc}"
    if not p.exists():
        return f"ERROR: {p} does not exist."
    try:
        if os.name == "nt":
            os.startfile(str(p))
        else:
            subprocess.Popen(["xdg-open", str(p)], creationflags=CREATE_NO_WINDOW)
        return f"Opened {p}."
    except Exception as exc:
        return f"ERROR: could not open {p}: {exc}"


# ---------------------------------------------------------------------------
# shell
# ---------------------------------------------------------------------------
UNSAFE_SHELL = re.compile(r"[;&|<>`$%{}\n\r]")


def _is_readonly(command, config):
    """Conservative: only a bare allow-listed command with simple arguments."""
    command = (command or "").strip()
    if not command or UNSAFE_SHELL.search(command):
        return False
    first = command.split(" ", 1)[0].lower()
    allowed = [c.lower() for c in
               config.get("agent", {}).get("read_only_commands", [])]
    return first in allowed


def run_shell(ctx, command, cwd=""):
    command = (command or "").strip()
    if not command:
        return "ERROR: the command is empty."
    if not ctx.config.get("agent", {}).get("allow_shell", True):
        return "ERROR: shell commands are disabled in config.json."
    confirm = bool(ctx.config.get("agent", {}).get("confirm_shell", True))
    if confirm and not (not ctx.cloud and _is_readonly(command, ctx.config)):
        if not _ask(ctx, "Run this command?", command):
            return "The user declined to run that command."

    workdir = None
    if cwd:
        try:
            workdir = str(_resolve_path(cwd, ctx.config))
        except Exception as exc:
            return f"ERROR: {exc}"

    timeout = float(ctx.config.get("agent", {}).get("timeout", 30))
    try:
        if os.name == "nt":
            script = ("[Console]::OutputEncoding=[Text.Encoding]::UTF8; "
                      + command)
            argv = ["powershell", "-NoProfile", "-NonInteractive",
                    "-Command", script]
            proc = subprocess.run(
                argv, capture_output=True, text=True, encoding="utf-8",
                errors="replace", timeout=timeout, cwd=workdir,
                creationflags=CREATE_NO_WINDOW)
        else:
            proc = subprocess.run(
                ["bash", "-lc", command], capture_output=True, text=True,
                timeout=timeout, cwd=workdir)
    except subprocess.TimeoutExpired:
        return f"ERROR: the command timed out after {timeout:g} seconds."
    except Exception as exc:
        return f"ERROR: could not run the command: {exc}"

    limit = int(ctx.config.get("agent", {}).get("max_output", 6000))
    out = (proc.stdout or "").strip()
    err = (proc.stderr or "").strip()
    text = f"Exit code: {proc.returncode}"
    if out:
        text += "\nOutput:\n" + out[:limit]
    if err:
        text += "\nErrors:\n" + err[:limit]
    if not out and not err:
        text += "\n(no output)"
    return text


# ---------------------------------------------------------------------------
# datetime and insertion
# ---------------------------------------------------------------------------
def get_datetime(ctx, kind="time"):
    now = datetime.now().astimezone()
    if (kind or "").lower() == "date":
        return now.strftime("Today is %A, %d %B %Y (%Y-%m-%d).")
    return now.strftime("It is %H:%M on %A, %d %B %Y.")


def insert_text(ctx, text):
    text = text or ""
    if not text.strip():
        return "ERROR: there is no text to insert."
    if ctx.insert is None:
        return "ERROR: text insertion is not available."
    if ctx.config.get("agent", {}).get("confirm_insert", True):
        preview = text if len(text) <= 700 else text[:700] + "…"
        if not _ask(ctx, "Insert this text?", preview):
            return "The user declined the insertion."
    if not ctx.insert(text):
        return "The insertion failed."
    return f"Inserted {len(text)} characters at the cursor."


def speak(ctx, text):
    if not (text or "").strip():
        return "ERROR: there is nothing to say."
    _say(ctx, text)
    return "Spoke the text."


# ---------------------------------------------------------------------------
# registry
# ---------------------------------------------------------------------------
def _params(props, required):
    return {"type": "object", "properties": props, "required": required}


S = {"type": "string"}
N = {"type": "number"}


def digikala_pictures(ctx, query, count=5):
    return pictures.show_digikala(query, ctx, count=count)


TOOLS = {
    "open_app": Tool(
        "open_app",
        "Open an installed Windows application by name (chrome, edge, notepad, "
        "calculator, settings, explorer, terminal, spotify, word, excel...).",
        _params({"name": S}, ["name"]), open_app),
    "open_url": Tool(
        "open_url", "Open a web page in the default browser.",
        _params({"url": S}, ["url"]), open_url),
    "web_search": Tool(
        "web_search",
        "Open a search engine page for a query. Returns no page contents; use "
        "browser_navigate and browser_snapshot when you need to read results.",
        _params({"query": S}, ["query"]), web_search),
    "browser_navigate": Tool(
        "browser_navigate",
        "Open an http(s) URL in the controlled browser and return the page "
        "title, visible text, and interactive elements. Use this for any "
        "website task instead of guessing what a page contains.",
        _params({"url": S}, ["url"]), browser_navigate),
    "browser_snapshot": Tool(
        "browser_snapshot",
        "Return the current page's title, URL, visible text, and interactive "
        "elements. Call it after actions or when the task asks for page data.",
        _params({}, []), browser_snapshot),
    "browser_click": Tool(
        "browser_click",
        "Click an element by its ARIA role and accessible name from the latest "
        "snapshot, or by CSS selector. Use nth (0-based) when the same role and "
        "name appears more than once. Returns the updated page snapshot.",
        _params({"role": S, "name": S, "selector": S, "nth": N},
                []), browser_click),
    "browser_type": Tool(
        "browser_type",
        "Fill a text field identified by ARIA role and accessible name (or CSS "
        "selector), then optionally press Enter. With no target, types into the "
        "focused element. submit=true already presses Enter; do not click the "
        "search button afterwards. Returns the updated page snapshot.",
        _params({"text": S, "role": S, "name": S, "selector": S, "nth": N,
                 "submit": {"type": "boolean"}}, ["text"]), browser_type),
    "browser_press": Tool(
        "browser_press",
        "Press a keyboard key in the page, such as Enter, Tab, Escape, "
        "PageDown, ArrowDown, or Control+L.",
        _params({"key": S}, ["key"]), browser_press),
    "browser_scroll": Tool(
        "browser_scroll",
        "Scroll the current page up or down and return the updated snapshot.",
        _params({"direction": {"type": "string", "enum": ["up", "down"]},
                 "pages": N}, []), browser_scroll),
    "browser_back": Tool(
        "browser_back",
        "Go back one page in the controlled browser and return the snapshot.",
        _params({}, []), browser_back),
    "media": Tool(
        "media", "Control media playback and system volume.",
        _params({"action": {"type": "string",
                            "enum": list(MEDIA_KEYS)}, }, ["action"]), media),
    "set_timer": Tool(
        "set_timer", "Start a countdown timer that notifies and speaks when done.",
        _params({"seconds": N, "label": S}, ["seconds"]), set_timer),
    "clipboard": Tool(
        "clipboard", "Read or write the clipboard.",
        _params({"action": {"type": "string", "enum": ["get", "set"]},
                 "text": S}, ["action"]), clipboard),
    "read_file": Tool(
        "read_file",
        "Read a text file under the user's home folder. Content may be sent to "
        "the configured brain.",
        _params({"path": S}, ["path"]), read_file, dangerous=True),
    "list_dir": Tool(
        "list_dir", "List the files in a folder under the user's home folder.",
        _params({"path": S}, ["path"]), list_dir),
    "write_file": Tool(
        "write_file",
        "Create or overwrite a text file under the user's home folder. The user "
        "is asked to confirm and an existing file is backed up.",
        _params({"path": S, "content": S}, ["path", "content"]), write_file,
        dangerous=True),
    "open_path": Tool(
        "open_path", "Open a file or folder with its default application.",
        _params({"path": S}, ["path"]), open_path),
    "run_shell": Tool(
        "run_shell",
        "Run a PowerShell command on Windows. Use it for system tasks, not for "
        "things another tool already does. The user confirms commands that are "
        "not safe read-only ones.",
        _params({"command": S, "cwd": S}, ["command"]), run_shell,
        dangerous=True),
    "get_datetime": Tool(
        "get_datetime", "Get the current local time or date.",
        _params({"kind": {"type": "string", "enum": ["time", "date"]}},
                ["kind"]), get_datetime),
    "insert_text": Tool(
        "insert_text",
        "Paste text at the cursor in the focused application. Use only when the "
        "user asks you to write or type something.",
        _params({"text": S}, ["text"]), insert_text, dangerous=True),
    "speak": Tool(
        "speak", "Say a short line out loud with text-to-speech.",
        _params({"text": S}, ["text"]), speak),
    "digikala_pictures": Tool(
        "digikala_pictures",
        "Open a separate local gallery with several official Digikala product "
        "pictures, titles, current prices, and product links. Normal Digikala "
        "search results already show the top product picture; use this only "
        "when the user asks for all pictures or a gallery.",
        _params({
            "query": S,
            "count": {
                "type": "integer",
                "minimum": 1,
                "maximum": 8,
                "description": "Number of products, default 5.",
            },
        }, ["query"]), digikala_pictures),
    "api_sites": Tool(
        "api_sites",
        "List the fast per-site API skills currently available. Use this when "
        "unsure whether a site can be searched without the browser.",
        _params({}, []), lambda ctx: site_api.describe()),
}

SITE_TOOL_NAMES = set()


def register_site_tools():
    """(Re)build the dynamic tools from site_api's current recipes."""
    for name in list(SITE_TOOL_NAMES):
        TOOLS.pop(name, None)
    SITE_TOOL_NAMES.clear()
    for spec in site_api.tool_specs():
        function = spec.get("function") or {}
        name = str(function.get("name") or "")
        if not name or name in TOOLS:
            continue

        def handler(ctx, _name=name, **kwargs):
            return site_api.execute_tool(_name, kwargs, ctx)

        TOOLS[name] = Tool(
            name,
            str(function.get("description") or ""),
            function.get("parameters") or _params({}, []),
            handler,
            dangerous=bool(spec.get("_risky")),
        )
        SITE_TOOL_NAMES.add(name)


def configure_site_api(config, log=None):
    """Reload custom recipes after config.json has been read."""
    site_cfg = (config or {}).get("site_api") or {}
    site_api.reload(site_cfg.get("path") or None, log=log)
    register_site_tools()


register_site_tools()


def tool_specs():
    specs = []
    for tool in TOOLS.values():
        specs.append({
            "type": "function",
            "function": {
                "name": tool.name,
                "description": tool.description,
                "parameters": tool.parameters,
            },
        })
    return specs


def execute(name, args, ctx):
    tool = TOOLS.get(name)
    if tool is None:
        return f"ERROR: unknown tool {name!r}."
    if not isinstance(args, dict):
        return "ERROR: tool arguments must be an object."
    try:
        return tool.handler(ctx, **args)
    except TypeError as exc:
        return f"ERROR: bad arguments for {name}: {exc}"
    except Exception as exc:
        return f"ERROR: {name} failed: {exc}"
