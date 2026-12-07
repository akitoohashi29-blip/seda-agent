#!/usr/bin/env python3
"""Tiny OpenAI-compatible chat client (also used for Ollama).

No SDK dependency: one POST per step, optional tool calling. Works with
OpenAI, OpenRouter, DeepSeek, Groq, LM Studio, Ollama's /v1 endpoint, and any
other compatible server.
"""

from __future__ import annotations

import json
import time
import urllib.error
import urllib.request


class BrainError(RuntimeError):
    pass


class Brain:
    def __init__(self, config, log=None):
        self.cfg = config
        self.brain = config.get("brain", {})
        self.log = log or (lambda *_: None)

    @property
    def provider(self):
        return (self.brain.get("provider") or "none").lower()

    @property
    def ready(self):
        if self.provider == "none":
            return False
        return bool(self.brain.get("base_url") and self.brain.get("model")
                    and (self.provider == "ollama"
                         or self.brain.get("api_key")))

    def _endpoint(self):
        base = (self.brain.get("base_url") or "").rstrip("/")
        if not base:
            raise BrainError("brain.base_url is not set")
        if base.endswith("/chat/completions"):
            return base
        return base + "/chat/completions"

    def chat(self, messages, tools=None):
        if not self.ready:
            raise BrainError("No brain configured (see config.example.json)")
        payload = {
            "model": self.brain.get("model"),
            "messages": messages,
            "temperature": float(self.brain.get("temperature", 0.2)),
        }
        if tools:
            payload["tools"] = tools
            payload["tool_choice"] = "auto"
        data = json.dumps(payload).encode("utf-8")
        headers = {"Content-Type": "application/json"}
        key = self.brain.get("api_key") or ""
        if key and self.provider != "ollama":
            headers["Authorization"] = "Bearer " + key

        last_error = None
        for attempt in range(3):
            request = urllib.request.Request(
                self._endpoint(), data=data, headers=headers, method="POST")
            try:
                timeout = float(self.brain.get("timeout", 60))
                with urllib.request.urlopen(request, timeout=timeout) as resp:
                    raw = resp.read().decode("utf-8", "replace")
                parsed = json.loads(raw)
                choices = parsed.get("choices") or []
                if not choices:
                    raise BrainError("The brain returned no choices.")
                message = choices[0].get("message") or {}
                message.setdefault("role", "assistant")
                message.setdefault("content", "")
                return message
            except urllib.error.HTTPError as exc:
                detail = ""
                try:
                    detail = exc.read().decode("utf-8", "replace")[:400]
                except Exception:
                    pass
                last_error = BrainError(
                    f"Brain HTTP {exc.code}: {detail or exc.reason}")
                if exc.code not in (429, 500, 502, 503, 504):
                    break
            except urllib.error.URLError as exc:
                last_error = BrainError(
                    f"Cannot reach the brain at {self._endpoint()}: "
                    f"{exc.reason}")
                break
            except (json.JSONDecodeError, BrainError) as exc:
                last_error = BrainError(f"Bad brain response: {exc}")
                break
            time.sleep(0.9 * (attempt + 1))
        raise last_error or BrainError("The brain request failed.")

    def ping(self):
        msg = self.chat([{"role": "user", "content": "Reply with OK."}])
        return (msg.get("content") or "").strip()
