#!/usr/bin/env python3
"""Learned task catalog shared with Jev.

Every successful LLM task is stored as a small skill:

* a description, example commands, and key details so Jev can recognize the
  same task when it is phrased differently;
* ``kind`` - ``answer`` (saved text), ``action`` (replay tool calls), or
  ``read`` (replay read tools, then one synthesis call);
* the saved answer or tool plan, and the model tier that first handled it.

Jev decides whether a command belongs to a stored task. Siri does not do local
intent matching or routing; it only executes the task Jev selected. The file is
local and can contain spoken commands, answers, and tool arguments. It is
ignored by git.
"""

from __future__ import annotations

import copy
import json
import re
import threading
import time
from pathlib import Path

MAX_TASKS = 50
MAX_COMMAND_CHARS = 300
MAX_ANSWER_CHARS = 2000
MAX_PLAN_CHARS = 20000
MAX_EXAMPLES = 5
MAX_DETAILS = 12
TOKEN_RE = re.compile(r"\w+", re.UNICODE)

CONTRACTIONS = {
    "what's": "what is", "who's": "who is", "where's": "where is",
    "when's": "when is", "why's": "why is", "how's": "how is",
    "that's": "that is", "it's": "it is", "i'm": "i am", "i've": "i have",
    "i'll": "i will", "don't": "do not", "doesn't": "does not",
    "didn't": "did not", "can't": "cannot", "won't": "will not",
    "isn't": "is not", "aren't": "are not", "wasn't": "was not",
    "weren't": "were not", "let's": "let us",
}

FILLERS = {
    "a", "an", "the", "please", "kindly", "just", "now", "today",
    "can", "could", "would", "will", "you", "your", "me", "my", "our", "us",
    "we", "i", "is", "are", "am", "be", "been", "being", "to", "for", "of",
    "in", "on", "at", "with", "about", "and", "then", "there", "here",
    "do", "does", "did", "tell", "show", "give", "want", "need", "like",
    "را", "به", "از", "که", "این", "آن", "و", "در", "با", "هم", "یک",
    "من", "تو", "او", "ما", "شما", "است", "هست", "کن", "کنم", "کنی",
    "کنید", "لطفا", "میخوام", "می‌خوام", "برام", "برایم", "یه", "رو",
}

# Verbs that describe what to do, not which thing to do. They are left out of
# the key details so "launch Chrome" and "open Chrome" share the same details.
GENERIC_ACTIONS = {
    "open", "launch", "start", "run", "close", "quit", "exit", "search",
    "find", "look", "get", "set", "play", "pause", "stop", "next",
    "previous", "show", "tell", "give", "make", "create", "write", "read",
    "list", "send", "check", "compare", "summarize", "explain", "translate",
    "fix", "use", "go", "turn", "help", "change", "add", "remove", "delete",
    "put", "copy", "paste", "type", "say", "speak", "ask", "repeat", "do",
    "باز", "بازکن", "بازکنید", "کن", "کنم", "کنی", "کنید", "جستجو",
    "پیدا", "بگیر", "بگذار", "تنظیم", "پخش", "بنویس", "بخوان", "بفرست",
    "مقایسه", "خلاصه", "توضیح", "ترجمه", "درست", "استفاده", "برو",
    "روشن", "خاموش", "حذف", "اضافه", "کپی", "تایپ", "بگو", "شروع",
}


def canonical(text):
    """Normalize a command so polite/filler variations share one key."""
    text = str(text).lower().replace("’", "'")
    for word, replacement in CONTRACTIONS.items():
        text = re.sub(r"\b" + re.escape(word) + r"\b", replacement, text)
    words = TOKEN_RE.findall(text)
    kept = [word for word in words if word not in FILLERS]
    return " ".join(kept or words)


def signature(text):
    """Content words that identify the task's key details."""
    words = canonical(text).split()
    kept = []
    for word in words:
        if word in GENERIC_ACTIONS:
            continue
        if word not in kept:
            kept.append(word)
    return kept or words


class TaskMemory:
    def __init__(self, path, log=None, max_tasks=MAX_TASKS):
        self.path = Path(path)
        self.log = log or (lambda *_: None)
        self.max_tasks = max(5, int(max_tasks))
        self._lock = threading.Lock()
        self._tasks = {}
        self._next_id = 1
        self._load()

    # -- storage ----------------------------------------------------------
    def _load(self):
        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
        except FileNotFoundError:
            return
        except Exception as exc:
            self.log(f"task memory: ignoring {self.path.name}: {exc}")
            return
        if not isinstance(data, dict):
            return
        self._next_id = max(1, int(data.get("next_id") or 1))
        tasks = data.get("tasks")
        if not isinstance(tasks, dict):
            return
        for task_id, item in tasks.items():
            if not isinstance(item, dict):
                continue
            command = " ".join(str(item.get("description") or "").split())
            kind = str(item.get("kind") or "")
            if not command or kind not in ("answer", "action", "read"):
                continue
            task = dict(item)
            task["id"] = str(task.get("id") or task_id)
            task["description"] = command[:MAX_COMMAND_CHARS]
            task["kind"] = kind
            task["examples"] = [
                " ".join(str(x).split())[:MAX_COMMAND_CHARS]
                for x in (task.get("examples") or []) if str(x).strip()
            ][:MAX_EXAMPLES]
            task["details"] = [
                str(x) for x in (task.get("details") or []) if str(x).strip()
            ][:MAX_DETAILS]
            task["hits"] = max(0, int(task.get("hits") or 0))
            task["updated"] = int(task.get("updated") or 0)
            task["expires"] = int(task.get("expires") or 0)
            task["source_hash"] = str(task.get("source_hash") or "")[:128]
            if kind in ("action", "read"):
                steps = task.get("steps")
                if not isinstance(steps, list) or not steps:
                    continue
                task["steps"] = [
                    {"name": str(step.get("name") or ""),
                     "args": step.get("args") if isinstance(
                         step.get("args"), dict) else {}}
                    for step in steps if isinstance(step, dict)
                ]
            self._tasks[task["id"]] = task

    def _save(self):
        payload = {
            "version": 2,
            "next_id": self._next_id,
            "tasks": self._tasks,
        }
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            tmp = self.path.with_suffix(self.path.suffix + ".tmp")
            tmp.write_text(
                json.dumps(payload, ensure_ascii=False, indent=2) + "\n",
                encoding="utf-8")
            tmp.replace(self.path)
        except Exception as exc:
            self.log(f"task memory: cannot save {self.path.name}: {exc}")

    def _trim(self):
        if len(self._tasks) <= self.max_tasks:
            return
        oldest = sorted(self._tasks.items(),
                        key=lambda item: (item[1].get("hits", 0),
                                          item[1].get("updated", 0)))
        for task_id, _ in oldest[:len(self._tasks) - self.max_tasks]:
            del self._tasks[task_id]

    def _prune(self, now):
        expired = [task_id for task_id, task in self._tasks.items()
                   if task.get("expires") and task["expires"] <= now]
        for task_id in expired:
            del self._tasks[task_id]
        return bool(expired)

    # -- public -----------------------------------------------------------
    def get(self, task_id):
        now = int(time.time())
        with self._lock:
            task = self._tasks.get(str(task_id))
            if task is None:
                return None
            if task.get("expires") and task["expires"] <= now:
                del self._tasks[str(task_id)]
                self._save()
                return None
            return copy.deepcopy(task)

    def catalog(self, limit=30):
        """Compact task list for Jev's choice question."""
        now = int(time.time())
        with self._lock:
            if self._prune(now):
                self._save()
            tasks = [copy.deepcopy(task) for task in self._tasks.values()]
        tasks.sort(key=lambda task: (task.get("hits", 0),
                                     task.get("updated", 0)), reverse=True)
        catalog = []
        for task in tasks[:max(0, int(limit))]:
            catalog.append({
                "id": task["id"],
                "description": task.get("description") or "",
                "kind": task.get("kind") or "answer",
                "examples": (task.get("examples") or [])[:3],
                "details": (task.get("details") or [])[:10],
            })
        return catalog

    def record_hit(self, task_id, command):
        """Remember another phrasing after Jev selects this task."""
        command = " ".join(str(command).split())[:MAX_COMMAND_CHARS]
        if not command:
            return
        with self._lock:
            task = self._tasks.get(str(task_id))
            if task is None:
                return
            task["hits"] = int(task.get("hits") or 0) + 1
            task["updated"] = int(time.time())
            examples = list(task.get("examples") or [])
            if command not in examples:
                examples.append(command)
            task["examples"] = examples[-MAX_EXAMPLES:]
            self._save()

    def create_task(self, command, kind, steps=None, answer="", tier="fast",
                    ttl=0, details=None, task_id=None, source_hash=""):
        """Store a successful task, updating a matching task when possible.

        ``task_id`` is the task Jev guessed even when it was not confident; if
        the LLM confirms a compatible plan, the new phrasing is added to that
        task instead of creating a duplicate.
        """
        command = " ".join(str(command).split())[:MAX_COMMAND_CHARS]
        if not command or kind not in ("answer", "action", "read"):
            return None
        clean = []
        if kind in ("action", "read"):
            for step in steps or []:
                name = str(step.get("name") or "")
                args = step.get("args")
                if not name or not isinstance(args, dict):
                    return None
                clean.append({"name": name, "args": args})
            if not clean:
                return None
            if len(json.dumps(clean, ensure_ascii=False)) > MAX_PLAN_CHARS:
                return None
        answer = str(answer or "").strip()[:MAX_ANSWER_CHARS]
        if kind == "answer" and not answer:
            return None
        source_hash = str(source_hash or "")[:128] if kind == "read" else ""
        if details:
            clean_details = []
            for item in details:
                word = " ".join(str(item).split())
                if word and word not in clean_details:
                    clean_details.append(word[:MAX_COMMAND_CHARS])
            details = clean_details[:MAX_DETAILS] or signature(command)
        else:
            details = signature(command)
        key = canonical(command)
        now = int(time.time())
        expires = now + ttl if ttl else 0
        with self._lock:
            existing = None
            requested = str(task_id or "")
            if requested and requested != "new":
                candidate = self._tasks.get(requested)
                if candidate is not None and candidate.get("kind") == kind:
                    old_names = [str(step.get("name") or "")
                                 for step in candidate.get("steps") or []]
                    new_names = [step["name"] for step in clean]
                    if kind == "answer" or old_names == new_names:
                        existing = candidate
            if existing is None:
                for task in self._tasks.values():
                    if any(canonical(example) == key
                           for example in task.get("examples") or []):
                        existing = task
                        break
            if existing is not None:
                existing["kind"] = kind
                existing["steps"] = clean
                existing["answer"] = answer
                existing["tier"] = "deep" if str(tier).lower() == "deep" \
                    else "fast"
                existing["expires"] = expires
                existing["details"] = details
                existing["source_hash"] = source_hash
                existing["updated"] = now
                examples = list(existing.get("examples") or [])
                if command not in examples:
                    examples.append(command)
                existing["examples"] = examples[-MAX_EXAMPLES:]
                task_id = existing["id"]
                created = False
            else:
                task_id = f"t{self._next_id}"
                self._next_id += 1
                self._tasks[task_id] = {
                    "id": task_id,
                    "description": command,
                    "kind": kind,
                    "examples": [command],
                    "details": details,
                    "steps": clean,
                    "answer": answer,
                    "tier": "deep" if str(tier).lower() == "deep" else "fast",
                    "source_hash": source_hash,
                    "hits": 0,
                    "created": now,
                    "updated": now,
                    "expires": expires,
                }
                created = True
            self._trim()
            self._save()
        try:
            self.log(f"task memory: {'created' if created else 'updated'} "
                     f"{task_id} ({kind})")
        except Exception:
            pass
        return task_id

    def refresh_answer(self, task_id, answer, source_hash=""):
        """Replace a read task's synthesized answer after fresh tool data."""
        answer = str(answer or "").strip()[:MAX_ANSWER_CHARS]
        if not answer:
            return False
        with self._lock:
            task = self._tasks.get(str(task_id))
            if task is None:
                return False
            task["answer"] = answer
            task["source_hash"] = str(source_hash or "")[:128]
            task["updated"] = int(time.time())
            self._save()
        return True

    def forget(self, task_id):
        with self._lock:
            if self._tasks.pop(str(task_id), None) is None:
                return False
            self._save()
        self.log("task memory: forgot a failed task")
        return True

    def count(self):
        with self._lock:
            return len(self._tasks)
