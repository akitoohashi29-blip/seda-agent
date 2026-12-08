#!/usr/bin/env python3
"""Learned website workflows, keyed by domain.

``task_memory.py`` is what Jev uses to recognize a repeat task. This file is
the complementary site notebook: when a browser task succeeds, its steps are
summarized under the site's domain. On a later *new* task for the same site,
Siri gives those workflows to the planning model as hints, so it does not have
to rediscover the search box or the checkout flow from scratch.

The file is local and git-ignored. It can contain spoken commands and typed
page values, so treat it like task memory: delete it to forget the sites.
"""

from __future__ import annotations

import copy
import json
import re
import threading
import time
from pathlib import Path
from urllib.parse import urlparse, urlunparse

from task_memory import canonical
from web import is_secret_text

MAX_SITES = 40
MAX_RECIPES = 8
MAX_COMMAND = 300
MAX_TEXT = 80
MAX_SELECTOR = 160
MAX_GUIDE_CHARS = 1500

BROWSER_STEPS = {
    "browser_navigate", "browser_snapshot", "browser_click", "browser_type",
    "browser_press", "browser_scroll", "browser_back",
}
DOMAIN_RE = re.compile(
    r"\b((?:[a-z0-9-]+\.)+"
    r"(?:com|org|net|io|ir|co|ai|dev|app|me|tv|edu|gov|info|xyz|shop|site|"
    r"online|cloud|page|link|news|store|club|pro|live|tech))\b", re.I)
WEB_HINT_RE = re.compile(
    r"\b(website|web site|site|page|browser|online|url|link|login|log in|"
    r"sign in|checkout|cart|search|download|upload|book|order|buy|"
    r"وب\s*سایت|سایت|صفحه|مرورگر|آنلاین|لینک|جستجو|خرید|سفارش)\b", re.I)
SENSITIVE_FIELD_RE = re.compile(
    r"(pass(word|code)?|pin|secret|token|api[ _-]?key|cvv|cvc|card|"
    r"iban|routing number|sort code|account number|"
    r"رمز|گذرواژه|شماره کارت|شماره حساب|کد امنیتی)", re.I)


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
    if len(labels) >= 3 and labels[-2] in {
            "co", "com", "org", "net", "gov", "ac", "edu"}:
        return ".".join(labels[-3:])
    return ".".join(labels[-2:])


def _site_name(domain):
    return domain.split(".")[0].replace("-", " ").strip()


def _trim(value, limit):
    text = " ".join(str(value or "").split())
    return text[:limit]


def _clean_url(value):
    try:
        parsed = urlparse(str(value or "").strip())
    except Exception:
        return ""
    if not parsed.scheme or not parsed.netloc:
        return _trim(value, 300)
    path = parsed.path
    # Search-result paths are meaningless without their query string, which is
    # deliberately dropped because it can contain the user's private request.
    if re.match(r"^/(?:s|search|results?|find|query)(?:/|$)", path, re.I):
        path = ""
    if len(path) > 180:
        path = path[:180]
    return urlunparse((parsed.scheme, parsed.netloc, path, "", "", ""))


def _clean_step(step):
    name = str(step.get("name") or "")
    if name not in BROWSER_STEPS:
        return None
    args = step.get("args") if isinstance(step.get("args"), dict) else {}
    target = " ".join(str(args.get(key) or "") for key in
                      ("name", "selector", "role"))
    clean = {}
    for key, value in args.items():
        if key == "url":
            clean[key] = _clean_url(value)
        elif key == "text":
            text = _trim(value, MAX_TEXT)
            if SENSITIVE_FIELD_RE.search(target) or is_secret_text(value):
                text = ""
            clean[key] = text
        elif key in ("role", "name"):
            clean[key] = _trim(value, MAX_TEXT)
        elif key == "selector":
            clean[key] = _trim(value, MAX_SELECTOR)
        elif key in ("key", "direction"):
            clean[key] = _trim(value, 40)
        elif key in ("nth", "pages"):
            try:
                clean[key] = int(value or 0)
            except Exception:
                pass
        elif key == "submit":
            clean[key] = bool(value)
    if not any(clean.values()):
        return None
    return {"name": name, "args": clean}


def _summarize_step(step):
    name = step.get("name")
    args = step.get("args") or {}
    if name == "browser_navigate":
        return "open " + (args.get("url") or "")
    if name == "browser_snapshot":
        return "read page"
    if name == "browser_click":
        target = args.get("name") or args.get("selector") or "element"
        role = args.get("role")
        return "click " + (f"{role} " if role else "") + f'"{target}"'
    if name == "browser_type":
        target = args.get("name") or args.get("selector")
        role = args.get("role")
        where = (f'{role} "{target}"' if target else "the focused field")
        value = args.get("text")
        text = f'type "{value}" into {where}' if value else f"fill {where}"
        if args.get("submit"):
            text += ", press Enter"
        return text
    if name == "browser_press":
        return f"press {args.get('key') or 'a key'}"
    if name == "browser_scroll":
        return f"scroll {args.get('direction') or 'down'}"
    if name == "browser_back":
        return "go back"
    return str(name or "step")


def _summarize(steps):
    return "; ".join(filter(None, (_summarize_step(step)
                                   for step in steps or [])))


class SiteMemory:
    def __init__(self, path, log=None, max_sites=MAX_SITES,
                 max_recipes=MAX_RECIPES):
        self.path = Path(path)
        self.log = log or (lambda *_: None)
        self.max_sites = max(5, int(max_sites))
        self.max_recipes = max(1, int(max_recipes))
        self._lock = threading.Lock()
        self._sites = {}
        self._load()

    # -- storage ----------------------------------------------------------
    def _load(self):
        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
        except FileNotFoundError:
            return
        except Exception as exc:
            self.log(f"site memory: ignoring {self.path.name}: {exc}")
            return
        if not isinstance(data, dict):
            return
        sites = data.get("sites")
        if not isinstance(sites, dict):
            return
        for domain, item in sites.items():
            if not isinstance(item, dict):
                continue
            domain = _domain("https://" + str(domain))
            if not domain:
                continue
            recipes = []
            for recipe in item.get("recipes") or []:
                if not isinstance(recipe, dict):
                    continue
                command = _trim(recipe.get("command"), MAX_COMMAND)
                steps = []
                for step in recipe.get("steps") or []:
                    clean = _clean_step(step)
                    if clean:
                        steps.append(clean)
                if not command or not steps:
                    continue
                recipes.append({
                    "command": command,
                    "steps": steps,
                    "task_id": str(recipe.get("task_id") or ""),
                    "hits": max(0, int(recipe.get("hits") or 0)),
                    "updated": int(recipe.get("updated") or 0),
                })
            if not recipes:
                continue
            self._sites[domain] = {
                "domain": domain,
                "name": _site_name(domain),
                "hits": max(0, int(item.get("hits") or 0)),
                "updated": int(item.get("updated") or 0),
                "recipes": recipes[:self.max_recipes],
            }

    def _save(self):
        payload = {"version": 1, "sites": self._sites}
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            tmp = self.path.with_suffix(self.path.suffix + ".tmp")
            tmp.write_text(
                json.dumps(payload, ensure_ascii=False, indent=2) + "\n",
                encoding="utf-8")
            tmp.replace(self.path)
        except Exception as exc:
            self.log(f"site memory: cannot save {self.path.name}: {exc}")

    def _trim(self):
        if len(self._sites) <= self.max_sites:
            return
        ranked = sorted(
            self._sites.items(),
            key=lambda item: (item[1].get("hits", 0),
                              item[1].get("updated", 0)))
        for domain, _ in ranked[:len(self._sites) - self.max_sites]:
            del self._sites[domain]

    # -- public -----------------------------------------------------------
    def record_task(self, command, steps, task_id=""):
        cleaned = []
        for step in steps or []:
            clean = _clean_step(step)
            if clean:
                cleaned.append(clean)
        if not cleaned:
            return ""
        url = ""
        for step in cleaned:
            if step["name"] == "browser_navigate":
                url = (step.get("args") or {}).get("url") or ""
                break
        domain = _domain(url)
        if not domain:
            return ""
        command = _trim(command, MAX_COMMAND)
        now = int(time.time())
        task_id = str(task_id or "")
        with self._lock:
            site = self._sites.get(domain)
            if site is None:
                site = {
                    "domain": domain,
                    "name": _site_name(domain),
                    "hits": 0,
                    "updated": now,
                    "recipes": [],
                }
                self._sites[domain] = site
            recipe = None
            for item in site["recipes"]:
                if task_id and item.get("task_id") == task_id:
                    recipe = item
                    break
                if canonical(item.get("command") or "") == canonical(command):
                    recipe = item
                    break
            if recipe is None:
                recipe = {"command": command, "steps": cleaned,
                          "task_id": task_id, "hits": 0, "updated": now}
                site["recipes"].append(recipe)
            else:
                recipe["command"] = command
                recipe["steps"] = cleaned
                recipe["task_id"] = task_id or recipe.get("task_id", "")
                recipe["updated"] = now
            site["recipes"] = sorted(
                site["recipes"],
                key=lambda item: (item.get("hits", 0),
                                  item.get("updated", 0)),
                reverse=True)[:self.max_recipes]
            site["updated"] = now
            self._trim()
            self._save()
        return domain

    def record_hit(self, task_id):
        task_id = str(task_id or "")
        if not task_id:
            return
        changed = False
        now = int(time.time())
        with self._lock:
            for site in self._sites.values():
                for recipe in site.get("recipes") or []:
                    if recipe.get("task_id") != task_id:
                        continue
                    recipe["hits"] = int(recipe.get("hits") or 0) + 1
                    recipe["updated"] = now
                    site["hits"] = int(site.get("hits") or 0) + 1
                    site["updated"] = now
                    changed = True
            if changed:
                self._save()
        return changed

    def guide_for_command(self, command, limit=3):
        command = str(command or "")
        lowered = " " + command.lower() + " "
        explicit = {match.group(1).lower()
                    for match in DOMAIN_RE.finditer(command)}
        fallback = bool(WEB_HINT_RE.search(command))
        with self._lock:
            sites = [copy.deepcopy(site) for site in self._sites.values()]
        ranked = []
        for site in sites:
            domain = site["domain"]
            name = site.get("name") or _site_name(domain)
            score = 0
            if domain in explicit:
                score = 3
            elif name and len(name) >= 3 and re.search(
                    r"\b" + re.escape(name) + r"\b", lowered):
                score = 2
            elif fallback:
                score = 1
            if score:
                ranked.append((score, site.get("hits", 0),
                               site.get("updated", 0), site))
        ranked.sort(key=lambda item: (item[0], item[1], item[2]),
                    reverse=True)
        if not ranked:
            return ""
        lines = [
            "Learned website workflows (adapt them to the new request and "
            "verify each step):"
        ]
        total = len(lines[0])
        for _, _, _, site in ranked[:max(1, int(limit))]:
            recipes = sorted(
                site.get("recipes") or [],
                key=lambda item: (item.get("hits", 0),
                                  item.get("updated", 0)),
                reverse=True)[:3]
            site_lines = [f"Site: {site['domain']}"]
            for recipe in recipes:
                summary = _summarize(recipe.get("steps"))
                if not summary:
                    continue
                site_lines.append(
                    f'  - "{recipe.get("command")}" -> {summary}')
            for line in site_lines:
                if total + len(line) + 1 > MAX_GUIDE_CHARS:
                    break
                lines.append(line)
                total += len(line) + 1
        return "\n".join(lines) if len(lines) > 1 else ""

    def count(self):
        with self._lock:
            return len(self._sites)
