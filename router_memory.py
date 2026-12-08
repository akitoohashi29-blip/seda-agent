#!/usr/bin/env python3
"""Persistent corrections for the Jev routing model.

Jev is stateless: it cannot remember that an earlier decision was wrong. When
the router abstains, or the agent overrides its choice, the resolved route is
stored here. Later router calls carry the relevant corrections into Jev's
state, and an exact repeat uses the stored route without another router call.

The file is local only and may contain the text of spoken commands. It is
ignored by git; delete it to forget every correction.
"""

from __future__ import annotations

import json
import re
import threading
import time
from pathlib import Path

MAX_ENTRIES = 200
MAX_COMMAND_CHARS = 240
MIN_SIMILARITY = 0.6
ROUTES = ("simple", "complex")
TOKEN_RE = re.compile(r"\w+", re.UNICODE)
STOPWORDS = {
    "a", "about", "again", "all", "an", "and", "are", "as", "at", "be", "but",
    "by", "can", "could", "do", "does", "for", "from", "get", "had", "has",
    "have", "he", "her", "him", "his", "i", "if", "in", "is", "it", "its",
    "just", "me", "my", "now", "of", "on", "or", "our", "please", "she", "so",
    "that", "the", "their", "them", "then", "there", "these", "they", "this",
    "to", "today", "was", "we", "were", "what", "when", "where", "which",
    "who", "why", "will", "with", "would", "you", "your",
    "آن", "از", "است", "این", "با", "برای", "به", "تا", "تو", "در", "را",
    "شما", "ما", "من", "هم", "و", "او", "چه", "چی", "که", "کن", "کنم",
    "کنی", "کنید", "هست", "یک",
}


def normalize(text):
    return " ".join(TOKEN_RE.findall(str(text).lower()))


def _tokens(text):
    words = set(TOKEN_RE.findall(str(text).lower()))
    meaningful = words - STOPWORDS
    return meaningful or words


class RouterMemory:
    def __init__(self, path, log=None):
        self.path = Path(path)
        self.log = log or (lambda *_: None)
        self._lock = threading.Lock()
        self._entries = {}
        self._load()

    # -- storage ----------------------------------------------------------
    def _load(self):
        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
        except FileNotFoundError:
            return
        except Exception as exc:
            self.log(f"router memory: ignoring {self.path.name}: {exc}")
            return
        entries = data.get("entries") if isinstance(data, dict) else data
        if not isinstance(entries, dict):
            return
        for item in entries.values():
            if not isinstance(item, dict):
                continue
            command = " ".join(str(item.get("command") or "").split())
            route = str(item.get("route") or "").lower()
            if not command or route not in ROUTES:
                continue
            self._entries[normalize(command)] = {
                "command": command[:MAX_COMMAND_CHARS],
                "route": route,
                "reason": str(item.get("reason") or "")[:120],
                "updated": int(item.get("updated") or 0),
                "count": max(1, int(item.get("count") or 1)),
            }

    def _save(self):
        payload = {"version": 1, "entries": self._entries}
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            tmp = self.path.with_suffix(self.path.suffix + ".tmp")
            tmp.write_text(
                json.dumps(payload, ensure_ascii=False, indent=2) + "\n",
                encoding="utf-8")
            tmp.replace(self.path)
        except Exception as exc:
            self.log(f"router memory: cannot save {self.path.name}: {exc}")

    def _trim(self):
        if len(self._entries) <= MAX_ENTRIES:
            return
        oldest = sorted(self._entries.items(),
                        key=lambda item: item[1].get("updated", 0))
        for key, _ in oldest[:len(self._entries) - MAX_ENTRIES]:
            del self._entries[key]

    # -- public -----------------------------------------------------------
    def recall(self, command):
        """Return the stored route for an exact normalized match."""
        key = normalize(command)
        with self._lock:
            entry = self._entries.get(key)
            return entry["route"] if entry else None

    def count(self):
        with self._lock:
            return len(self._entries)

    def learn(self, command, route, reason=""):
        """Store or replace the correct route for a command."""
        route = str(route).lower()
        command = " ".join(str(command).split())[:MAX_COMMAND_CHARS]
        if route not in ROUTES or not command:
            return
        key = normalize(command)
        if not key:
            return
        with self._lock:
            old = self._entries.get(key) or {}
            self._entries[key] = {
                "command": command,
                "route": route,
                "reason": str(reason or "")[:120],
                "updated": int(time.time()),
                "count": int(old.get("count", 0)) + 1,
            }
            self._trim()
            self._save()
        try:
            self.log(f"router memory: learned {route} for {command[:60]!r}")
        except Exception:
            pass

    def _scored(self, command):
        key = normalize(command)
        wanted = _tokens(command)
        with self._lock:
            entries = [dict(entry) for entry in self._entries.values()
                       if normalize(entry["command"]) != key]
        scored = []
        for entry in entries:
            tokens = _tokens(entry["command"])
            union = wanted | tokens
            overlap = len(wanted & tokens)
            if not union or not overlap:
                score = 0.0
            else:
                # A short correction should still match a slightly longer
                # request that repeats its key words.
                containment = overlap / min(len(wanted), len(tokens))
                score = max(overlap / len(union), containment)
            if score >= MIN_SIMILARITY:
                scored.append((score, entry.get("updated", 0), entry))
        scored.sort(key=lambda item: (item[0], item[1]), reverse=True)
        return scored

    def suggest(self, command):
        """Return the route of the closest learned correction, if any."""
        scored = self._scored(command)
        return scored[0][2]["route"] if scored else None

    def examples(self, command, limit=6):
        """Return the most similar corrections to teach the router."""
        scored = self._scored(command)
        examples = []
        for _, _, entry in scored[:max(0, int(limit))]:
            example = {"command": entry["command"], "route": entry["route"]}
            if entry.get("reason"):
                example["reason"] = entry["reason"]
            examples.append(example)
        return examples
