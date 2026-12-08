#!/usr/bin/env python3
"""Optional Playwright browser control for Siri.

The rest of the app only imports this module when a browser tool is actually
called. Playwright is started once in a dedicated worker thread, because its
synchronous API is not thread-safe and the assistant runs tool calls from a
different thread. The browser uses a local persistent profile so logins can
survive restarts, and it prefers the Chrome (then Edge) already installed on
Windows instead of downloading a second browser.
"""

from __future__ import annotations

import atexit
import os
import queue
import re
import threading
from pathlib import Path
from urllib.parse import urlparse

BASE = Path(__file__).resolve().parent

RISKY_LABEL = re.compile(
    r"\b(buy|purchase|pay|checkout|order|delete|remove|transfer|send|"
    r"post|publish|subscribe|unsubscribe|book|reserve|cancel|confirm|"
    r"download|install)\b",
    re.I,
)
SENSITIVE_LABEL = re.compile(
    r"(pass(word|code)?|pin\b|secret|token|api[ _-]?key|cvv|cvc|"
    r"card\s*(number|no)?|credit card|security code|otp|one[ -]?time code|"
    r"iban|routing number|sort code|account number|"
    r"رمز|گذرواژه|شماره کارت|شماره حساب|کد امنیتی)",
    re.I,
)
SECRET_TEXT_RE = re.compile(r"^\s*(?:\d[ -]?){13,19}\s*$")

SAFE_URL = re.compile(r"^https?://", re.I)
DOMAIN_LIKE = re.compile(r"^[\w-]+(?:\.[\w-]+)+(?:[/?#].*)?$", re.I)
KEY_NAMES = {
    "enter": "Enter", "return": "Enter", "tab": "Tab", "escape": "Escape",
    "esc": "Escape", "space": "Space", "backspace": "Backspace",
    "delete": "Delete", "home": "Home", "end": "End",
    "pageup": "PageUp", "pagedown": "PageDown",
    "arrowup": "ArrowUp", "arrowdown": "ArrowDown",
    "arrowleft": "ArrowLeft", "arrowright": "ArrowRight",
}

SNAPSHOT_JS = r"""
() => {
  const maxElements = %d;
  const clean = (value) => String(value || '')
    .replace(/\s+/g, ' ').trim();
  const visible = (el) => {
    if (!el || !el.isConnected) return false;
    const style = window.getComputedStyle(el);
    if (!style || style.visibility === 'hidden' || style.display === 'none'
        || style.opacity === '0') return false;
    const rect = el.getBoundingClientRect();
    return rect.width >= 2 && rect.height >= 2;
  };
  const roleOf = (el) => {
    const explicit = clean(el.getAttribute('role')).toLowerCase();
    if (explicit) return explicit;
    const tag = el.tagName.toLowerCase();
    if (tag === 'a') return 'link';
    if (tag === 'button' || tag === 'summary') return 'button';
    if (tag === 'select') return 'combobox';
    if (tag === 'textarea') return 'textbox';
    if (el.isContentEditable) return 'textbox';
    if (tag === 'input') {
      const type = (el.getAttribute('type') || 'text').toLowerCase();
      if (type === 'checkbox') return 'checkbox';
      if (type === 'radio') return 'radio';
      if (type === 'range') return 'slider';
      if (type === 'number') return 'spinbutton';
      if (type === 'search') return 'searchbox';
      if (['submit', 'button', 'reset', 'image'].includes(type)) {
        return 'button';
      }
      if (type === 'hidden' || type === 'file') return '';
      return 'textbox';
    }
    return '';
  };
  const nameOf = (el) => {
    const aria = clean(el.getAttribute('aria-label'));
    if (aria) return aria.slice(0, 120);
    const labelled = clean(el.getAttribute('aria-labelledby'));
    if (labelled) {
      const scope = el.getRootNode ? el.getRootNode() : document;
      const text = labelled.split(' ')
        .map((id) => {
          const node = scope.getElementById ? scope.getElementById(id) : null;
          return node ? clean(node.innerText || node.textContent) : '';
        })
        .filter(Boolean).join(' ');
      if (text) return text.slice(0, 120);
    }
    const tag = el.tagName.toLowerCase();
    if (tag === 'input' || tag === 'textarea' || tag === 'select') {
      const root = el.getRootNode ? el.getRootNode() : document;
      if (el.id && root.querySelectorAll) {
        for (const label of root.querySelectorAll('label')) {
          if (label.htmlFor === el.id) {
            const labelText = clean(label.innerText || label.textContent);
            if (labelText) return labelText.slice(0, 120);
          }
        }
      }
      const wrapping = el.closest ? el.closest('label') : null;
      if (wrapping) {
        const labelText = clean(wrapping.innerText || wrapping.textContent);
        if (labelText) return labelText.slice(0, 120);
      }
      const type = (el.getAttribute('type') || 'text').toLowerCase();
      if (['submit', 'button', 'reset'].includes(type)) {
        const value = clean(el.value);
        if (value) return value.slice(0, 120);
      }
      const placeholder = clean(el.getAttribute('placeholder'));
      if (placeholder) return placeholder.slice(0, 120);
      const title = clean(el.getAttribute('title'));
      if (title) return title.slice(0, 120);
      const name = clean(el.getAttribute('name'));
      if (name) return name.slice(0, 120);
      const id = clean(el.id);
      if (id) return id.slice(0, 120);
      if (type === 'password') {
        return 'password field';
      }
    }
    const text = clean(el.innerText);
    if (text) return text.slice(0, 120);
    const image = el.querySelector ? el.querySelector('img[alt]') : null;
    if (image) {
      const alt = clean(image.getAttribute('alt'));
      if (alt) return alt.slice(0, 120);
    }
    const title = clean(el.getAttribute('title'));
    if (title) return title.slice(0, 120);
    const id = clean(el.id);
    if (id) return id.slice(0, 120);
    return '';
  };
  const items = [];
  const selector =
    'a,button,input,textarea,select,summary,[role],[contenteditable="true"]';
  const nodes = [];
  const collect = (root) => {
    if (!root) return;
    for (const el of root.querySelectorAll(selector)) nodes.push(el);
    for (const el of root.querySelectorAll('*')) {
      if (el.shadowRoot) collect(el.shadowRoot);
    }
  };
  collect(document);
  for (const el of nodes) {
    if (items.length >= maxElements) break;
    if (!visible(el)) continue;
    const role = roleOf(el);
    if (!role) continue;
    const name = nameOf(el);
    if (!name) continue;
    let state = '';
    if (el.tagName === 'INPUT') {
      const type = (el.getAttribute('type') || 'text').toLowerCase();
      if (type === 'checkbox' || type === 'radio') {
        state = el.checked ? 'checked' : 'unchecked';
      } else if (type === 'password') {
        state = 'password';
      } else if (el.value) {
        state = 'filled';
      }
    }
    if (el.disabled) state = state ? state + ', disabled' : 'disabled';
    if (el.getAttribute('aria-expanded') === 'true') {
      state = state ? state + ', expanded' : 'expanded';
    }
    items.push({role: role, name: name, state: state});
  }
  return {
    title: document.title || '',
    text: document.body ? (document.body.innerText || '') : '',
    elements: items,
  };
}
"""


class BrowserError(RuntimeError):
    pass


def is_risky(label):
    return bool(RISKY_LABEL.search(str(label or "")))


def is_sensitive(label):
    return bool(SENSITIVE_LABEL.search(str(label or "")))


def is_secret_text(text):
    """True for a value shaped like a payment card number."""
    return bool(SECRET_TEXT_RE.match(str(text or "")))


def _domain(url):
    try:
        host = (urlparse(url).hostname or "").lower()
    except Exception:
        return ""
    if host.startswith("www."):
        host = host[4:]
    labels = [part for part in host.split(".") if part]
    if len(labels) < 2:
        return host
    # Trim subdomains but keep common second-level registries together.
    if len(labels) >= 3 and labels[-2] in {
            "co", "com", "org", "net", "gov", "ac", "edu"}:
        return ".".join(labels[-3:])
    return ".".join(labels[-2:])


def _normalize_url(url):
    url = str(url or "").strip()
    if not url:
        raise BrowserError("No URL was given.")
    if not SAFE_URL.match(url):
        if url.startswith("www.") or DOMAIN_LIKE.match(url):
            url = "https://" + url
        else:
            raise BrowserError(f"Refusing a non-http URL: {url!r}")
    return url


def _settle(page, milliseconds=450):
    try:
        page.wait_for_timeout(milliseconds)
    except Exception:
        pass


class _WorkerSession:
    """All Playwright objects live in the worker thread that creates them."""

    def __init__(self, config, log):
        self.cfg = config
        self.log = log or (lambda *_: None)
        web_cfg = config.get("web", {})
        self.web_cfg = web_cfg
        self.timeout_ms = int(float(web_cfg.get("timeout", 25)) * 1000)
        self.text_chars = max(500, int(web_cfg.get("text_chars", 6000)))
        self.max_elements = max(10, int(web_cfg.get("max_elements", 80)))
        self.headless = bool(web_cfg.get("headless", False))
        profile = str(web_cfg.get("profile") or ".siri-browser")
        path = Path(profile)
        if not path.is_absolute():
            path = BASE / path
        self.profile = path
        self.playwright = None
        self.context = None
        self.browser_name = ""

    # -- lifecycle --------------------------------------------------------
    def start(self):
        try:
            from playwright.sync_api import sync_playwright
        except Exception as exc:
            raise BrowserError(
                "Web control needs Playwright. Run: "
                "python -m pip install playwright") from exc
        self.profile.mkdir(parents=True, exist_ok=True)
        self.playwright = sync_playwright().start()
        errors = []
        for options in self._launch_options():
            try:
                self.context = self.playwright.chromium.launch_persistent_context(
                    str(self.profile),
                    headless=self.headless,
                    timeout=self.timeout_ms,
                    viewport={"width": 1366, "height": 900},
                    accept_downloads=False,
                    no_viewport=False,
                    args=["--no-first-run", "--no-default-browser-check"],
                    **options,
                )
                self.browser_name = (options.get("channel")
                                     or options.get("executable_path")
                                     or "chromium")
                self.context.set_default_timeout(self.timeout_ms)
                self.context.set_default_navigation_timeout(self.timeout_ms)
                self.log(f"web: browser ready ({self.browser_name})")
                return
            except Exception as exc:
                errors.append(str(exc).splitlines()[0][:220])
        self._stop_playwright()
        raise BrowserError(
            "Could not start Chrome, Edge, or Chromium. " + " | ".join(errors))

    def _launch_options(self):
        requested = str(self.web_cfg.get("browser") or "auto").lower()
        explicit = str(self.web_cfg.get("browser_path") or "").strip()
        if explicit:
            yield {"executable_path": explicit}
        if requested in ("msedge", "edge"):
            yield {"channel": "msedge"}
        elif requested == "chrome":
            yield {"channel": "chrome"}
        elif requested == "chromium":
            yield {}
        elif requested == "auto":
            yield {"channel": "chrome"}
            yield {"channel": "msedge"}
            for path in (
                r"C:\Program Files\Google\Chrome\Application\chrome.exe",
                r"C:\Program Files (x86)\Google\Chrome\Application\chrome.exe",
                r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
                r"C:\Program Files\Microsoft\Edge\Application\msedge.exe",
            ):
                if os.path.exists(path):
                    yield {"executable_path": path}
            yield {}

    def _stop_playwright(self):
        try:
            if self.playwright is not None:
                self.playwright.stop()
        except Exception:
            pass
        self.playwright = None

    def close(self):
        try:
            if self.context is not None:
                self.context.close()
        except Exception:
            pass
        self.context = None
        self._stop_playwright()

    def alive(self):
        """False when the user closed the controlled browser window."""
        try:
            browser = self.context.browser if self.context is not None else None
            return bool(browser is not None and browser.is_connected())
        except Exception:
            return False

    # -- page helpers -----------------------------------------------------
    def _page(self):
        if self.context is None:
            raise BrowserError("The browser is not ready.")
        for page in reversed(self.context.pages):
            try:
                if not page.is_closed():
                    return page
            except Exception:
                continue
        return self.context.new_page()

    def _snapshot(self, page, prefix=""):
        try:
            data = page.evaluate(SNAPSHOT_JS % self.max_elements)
        except Exception as exc:
            raise BrowserError(f"Could not read the page: {exc}") from exc
        title = " ".join(str(data.get("title") or "").split())
        url = page.url
        text = str(data.get("text") or "").strip()
        for frame in page.frames:
            if frame == page.main_frame:
                continue
            try:
                frame_text = frame.evaluate(
                    "() => document.body ? document.body.innerText : ''")
            except Exception:
                continue
            frame_text = str(frame_text or "").strip()
            if frame_text:
                text += f"\n\n[frame {frame.url}]\n{frame_text[:1200]}"
        if len(text) > self.text_chars:
            text = text[:self.text_chars] + "\n… (page text truncated)"
        elements = data.get("elements") or []
        counts = {}
        for item in elements:
            key = (item.get("role"), item.get("name"))
            counts[key] = counts.get(key, 0) + 1
        lines = []
        shown = {}
        for item in elements:
            role = str(item.get("role") or "")
            name = str(item.get("name") or "").replace('"', "'")
            key = (role, name)
            index = shown.get(key, 0)
            shown[key] = index + 1
            line = f'- {role} "{name}"'
            state = str(item.get("state") or "")
            if state:
                line += f" ({state})"
            if counts.get(key, 0) > 1:
                line += f" nth={index}"
            lines.append(line)
        parts = []
        if prefix:
            parts.append(prefix)
        parts.append(f"Page: {title or '(untitled)'}")
        parts.append(f"URL: {url}")
        parts.append("Visible text:")
        parts.append(text or "(no visible text)")
        parts.append("")
        parts.append(f"Interactive elements ({len(elements)}):")
        parts.extend(lines or ["(none found)"])
        return "\n".join(parts)

    def _find(self, page, role="", name="", selector="", nth=0,
              fill=False):
        role = str(role or "").strip().lower()
        name = str(name or "").strip()
        selector = str(selector or "").strip()
        try:
            nth = max(0, int(nth or 0))
        except Exception:
            nth = 0
        if selector:
            locator = page.locator(selector)
            if locator.count() <= nth:
                raise BrowserError(f"No element matches selector {selector!r}.")
            return locator.nth(nth), f"selector {selector!r}"
        if name:
            roles = (
                ("textbox", "searchbox", "combobox", "spinbutton")
                if fill else
                ("button", "link", "tab", "menuitem", "option", "checkbox",
                 "radio", "switch", "textbox", "searchbox", "combobox")
            )
            tried = []
            if role:
                tried.append(role)
            tried.extend(item for item in roles if item not in tried)
            for candidate in tried:
                try:
                    locator = page.get_by_role(
                        candidate, name=name, exact=False)
                    if locator.count() > nth:
                        return locator.nth(nth), f'{candidate} "{name}"'
                except Exception:
                    continue
            try:
                locator = page.get_by_text(name, exact=False)
                if locator.count() > nth:
                    return locator.nth(nth), f'text "{name}"'
            except Exception:
                pass
            raise BrowserError(f'Could not find {role or "element"} "{name}".')
        raise BrowserError("Give a role and name, or a CSS selector.")

    # -- tools ------------------------------------------------------------
    def navigate(self, url):
        page = self._page()
        target = _normalize_url(url)
        response = None
        try:
            response = page.goto(target, wait_until="domcontentloaded")
        except Exception as exc:
            raise BrowserError(f"Could not open {target}: {exc}") from exc
        _settle(page)
        prefix = f"Opened {page.url}"
        try:
            if response is not None and response.status >= 400:
                prefix += f" (HTTP {response.status})"
        except Exception:
            pass
        return self._snapshot(page, prefix=prefix)

    def snapshot(self):
        page = self._page()
        _settle(page, 200)
        return self._snapshot(page)

    def click(self, role="", name="", selector="", nth=0):
        page = self._page()
        locator, label = self._find(page, role, name, selector, nth)
        try:
            locator.wait_for(state="visible", timeout=min(self.timeout_ms, 8000))
            locator.click(timeout=self.timeout_ms)
        except Exception as exc:
            raise BrowserError(f"Could not click {label}: {exc}") from exc
        _settle(page)
        return self._snapshot(page, prefix=f"Clicked {label}.")

    def type(self, text, role="", name="", selector="", nth=0, submit=False):
        page = self._page()
        text = str(text or "")
        if role or name or selector:
            locator, label = self._find(
                page, role, name, selector, nth, fill=True)
            try:
                tag = str(locator.evaluate(
                    "el => el.tagName.toLowerCase()"))
                if tag == "select":
                    try:
                        locator.select_option(label=text)
                    except Exception:
                        locator.select_option(value=text)
                else:
                    locator.fill(text, timeout=self.timeout_ms)
                if submit:
                    locator.press("Enter", timeout=self.timeout_ms)
            except Exception as exc:
                raise BrowserError(f"Could not type into {label}: {exc}") from exc
            prefix = f"Filled {label}" + (" and pressed Enter." if submit else ".")
        else:
            try:
                page.keyboard.type(text)
                if submit:
                    page.keyboard.press("Enter")
            except Exception as exc:
                raise BrowserError(f"Could not type: {exc}") from exc
            prefix = "Typed into the focused element" + (
                " and pressed Enter." if submit else ".")
        _settle(page)
        return self._snapshot(page, prefix=prefix)

    def press(self, key):
        page = self._page()
        key = str(key or "").strip()
        if not key or len(key) > 40:
            raise BrowserError("Give a single keyboard key.")
        normalized = KEY_NAMES.get(key.lower(), key)
        try:
            page.keyboard.press(normalized)
        except Exception as exc:
            raise BrowserError(f"Could not press {key!r}: {exc}") from exc
        _settle(page)
        return self._snapshot(page, prefix=f"Pressed {normalized}.")

    def scroll(self, direction="down", pages=1):
        page = self._page()
        direction = str(direction or "down").lower()
        try:
            pages = max(1, min(10, int(pages or 1)))
        except Exception:
            pages = 1
        delta = (1 if direction == "down" else -1) * pages * 700
        try:
            page.evaluate(
                "(delta) => window.scrollBy(0, delta)", delta)
        except Exception as exc:
            raise BrowserError(f"Could not scroll: {exc}") from exc
        _settle(page, 250)
        return self._snapshot(page, prefix=f"Scrolled {direction}.")

    def back(self):
        page = self._page()
        try:
            page.go_back(wait_until="domcontentloaded")
        except Exception as exc:
            raise BrowserError(f"Could not go back: {exc}") from exc
        _settle(page)
        return self._snapshot(page, prefix="Went back.")


class Browser:
    """Thread-safe facade around one Playwright session."""

    def __init__(self, config, log=None):
        self.cfg = config
        self.log = log or (lambda *_: None)
        self._lock = threading.Lock()
        self._queue = None
        self._thread = None
        self._ready = threading.Event()
        self._startup_error = None
        self._closed = False

    def _start_locked(self):
        if self._thread is not None and self._thread.is_alive():
            return
        if self._startup_error is not None:
            return
        self._ready.clear()
        self._queue = queue.Queue()
        self._thread = threading.Thread(
            target=self._run, args=(self._queue,), daemon=True,
            name="siri-browser")
        self._thread.start()

    def _new_session(self):
        session = _WorkerSession(self.cfg, self.log)
        session.start()
        return session

    def _run(self, jobs):
        try:
            session = self._new_session()
        except Exception as exc:
            self._startup_error = exc
            self._ready.set()
            return
        self._ready.set()
        while True:
            job = jobs.get()
            if job is None:
                break
            action, kwargs, box, done = job
            try:
                if not session.alive():
                    self.log("web: the browser was closed; reopening it")
                    try:
                        session.close()
                    except Exception:
                        pass
                    session = self._new_session()
                box["result"] = getattr(session, action)(**kwargs)
            except Exception as exc:
                box["error"] = exc
                if not session.alive():
                    try:
                        session.close()
                    except Exception:
                        pass
                    try:
                        session = self._new_session()
                    except Exception as restart_exc:
                        self.log(f"web: cannot reopen the browser: {restart_exc}")
            finally:
                done.set()
        try:
            session.close()
        except Exception:
            pass

    def call(self, action, **kwargs):
        if not self.cfg.get("web", {}).get("enabled", True):
            raise BrowserError("Web control is disabled in config.json.")
        with self._lock:
            if self._closed:
                raise BrowserError("The browser has been closed.")
            self._start_locked()
            if self._startup_error is not None:
                raise BrowserError(str(self._startup_error))
            if not self._ready.wait(45):
                raise BrowserError(
                    "The browser did not start in time. Check that Edge or "
                    "Chrome is installed and close any stuck browser window.")
            if self._startup_error is not None:
                raise BrowserError(str(self._startup_error))
            jobs = self._queue
            box = {}
            done = threading.Event()
            jobs.put((action, kwargs, box, done))
            if not done.wait(max(15, int(float(
                    self.cfg.get("web", {}).get("timeout", 25)) * 2))):
                raise BrowserError("The browser action timed out.")
            if "error" in box:
                raise BrowserError(str(box["error"]))
            return box.get("result") or ""

    def close(self):
        with self._lock:
            self._closed = True
            jobs = self._queue
            thread = self._thread
        if jobs is not None:
            try:
                jobs.put(None)
            except Exception:
                pass
        if thread is not None:
            thread.join(timeout=5)


_BROWSER = None
_BROWSER_LOCK = threading.Lock()


def _get_browser(config, log=None):
    global _BROWSER
    with _BROWSER_LOCK:
        if _BROWSER is None:
            _BROWSER = Browser(config, log=log)
        return _BROWSER


def call(config, log, action, **kwargs):
    """Run one browser action and return its text result."""
    return _get_browser(config, log).call(action, **kwargs)


def is_available():
    """True when the optional Playwright package can be imported."""
    try:
        import playwright  # noqa: F401
        return True
    except Exception:
        return False


def shutdown():
    global _BROWSER
    with _BROWSER_LOCK:
        browser = _BROWSER
        _BROWSER = None
    if browser is not None:
        browser.close()


atexit.register(shutdown)
