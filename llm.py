#!/usr/bin/env python3
"""OpenAI-compatible chat client, plus an optional System One router.

No SDK dependency: one POST per step, optional tool calling. Works with
OpenAI, OpenRouter, DeepSeek, Groq, LM Studio, Ollama's /v1 endpoint, and any
other compatible server.

A second, cheaper model can act as a router. Jev (TypeSafe) is a decision
model rather than a chat model, so it is called through its native
`/v1/systemone` endpoint. If no router is configured, the app uses local
heuristics to choose between the fast and deep chat models.
"""

from __future__ import annotations

import json
import time
import urllib.error
import urllib.request
from pathlib import Path

from router_memory import RouterMemory


class BrainError(RuntimeError):
    pass


class Brain:
    def __init__(self, config, log=None):
        self.cfg = config
        self.brain = config.get("brain", {})
        self.log = log or (lambda *_: None)
        self._opener = self._build_opener()
        self.memory = None
        if (self.router_model and self.router_mode != "off"
                and bool(self.brain.get("router_learn", True))):
            raw = str(self.brain.get("router_memory") or "router_memory.json")
            path = Path(raw)
            if not path.is_absolute():
                path = Path(__file__).resolve().parent / path
            self.memory = RouterMemory(path, log=self.log)

    def _build_opener(self):
        proxy = str(self.brain.get("proxy") or "").strip()
        if proxy.lower() == "direct":
            return urllib.request.build_opener(urllib.request.ProxyHandler({}))
        if proxy:
            if "://" not in proxy:
                proxy = "http://" + proxy
            return urllib.request.build_opener(
                urllib.request.ProxyHandler({"http": proxy, "https": proxy}))
        return None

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

    @property
    def deep_model(self):
        return self.brain.get("model")

    @property
    def fast_model(self):
        return self.brain.get("fast_model") or self.deep_model

    @property
    def router_model(self):
        return self.brain.get("router_model") or ""

    @property
    def router_mode(self):
        return (self.brain.get("router_mode") or "auto").lower()

    def _headers(self):
        headers = {"Content-Type": "application/json"}
        key = self.brain.get("api_key") or ""
        if key and self.provider != "ollama":
            headers["Authorization"] = "Bearer " + key
        return headers

    def _endpoint(self):
        base = (self.brain.get("base_url") or "").rstrip("/")
        if not base:
            raise BrainError("brain.base_url is not set")
        if base.endswith("/chat/completions"):
            return base
        return base + "/chat/completions"

    def _systemone_endpoint(self):
        base = (self.brain.get("base_url") or "").rstrip("/")
        if not base:
            raise BrainError("brain.base_url is not set")
        if base.endswith("/chat/completions"):
            base = base[:-len("/chat/completions")]
        if base.endswith("/systemone"):
            return base
        return base + "/systemone"

    def _open(self, request, timeout):
        if self._opener is not None:
            return self._opener.open(request, timeout=timeout)
        return urllib.request.urlopen(request, timeout=timeout)

    def _post_json(self, url, payload, timeout, retries=1):
        data = json.dumps(payload).encode("utf-8")
        headers = self._headers()
        last_error = None
        attempts = max(1, int(retries))
        for attempt in range(attempts):
            request = urllib.request.Request(
                url, data=data, headers=headers, method="POST")
            try:
                with self._open(request, timeout) as resp:
                    raw = resp.read().decode("utf-8", "replace")
                return json.loads(raw)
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
                    f"Cannot reach {url}: {exc.reason}")
                break
            except (json.JSONDecodeError, BrainError) as exc:
                last_error = BrainError(f"Bad brain response: {exc}")
                break
            if attempt + 1 < attempts:
                time.sleep(0.9 * (attempt + 1))
        raise last_error or BrainError("The brain request failed.")

    def chat(self, messages, tools=None, model=None):
        if not self.ready:
            raise BrainError("No brain configured (see config.example.json)")
        payload = {
            "model": model or self.deep_model,
            "messages": messages,
            "temperature": float(self.brain.get("temperature", 0.2)),
        }
        if tools:
            payload["tools"] = tools
            payload["tool_choice"] = "auto"
        parsed = self._post_json(
            self._endpoint(), payload,
            timeout=float(self.brain.get("timeout", 60)), retries=3)
        choices = parsed.get("choices") or []
        if not choices:
            raise BrainError("The brain returned no choices.")
        message = choices[0].get("message") or {}
        message.setdefault("role", "assistant")
        message.setdefault("content", "")
        usage = parsed.get("usage") or {}
        if usage:
            prompt = usage.get("prompt_tokens", usage.get("input_tokens", "?"))
            completion = usage.get("completion_tokens",
                                  usage.get("output_tokens", "?"))
            self.log(f"chat: {payload['model']} in={prompt} out={completion}")
        return message

    def ping(self, model=None):
        msg = self.chat([{"role": "user", "content": "Reply with OK."}],
                        model=model)
        return (msg.get("content") or "").strip()

    def recall_route(self, command):
        """Return a learned route for an exact repeat, or ``None``."""
        if self.memory is None:
            return None
        return self.memory.recall(command)

    def suggest_route(self, command):
        """Return the route of the closest learned correction, or ``None``."""
        if self.memory is None:
            return None
        return self.memory.suggest(command)

    def learn_route(self, command, tier, reason=""):
        """Remember the route that actually worked for a command."""
        if self.memory is None:
            return
        route = "complex" if str(tier).lower() in ("complex", "deep") \
            else "simple"
        self.memory.learn(command, route, reason)

    def route_complexity(self, command):
        """Ask the router whether this needs the fast or the deep model.

        Returns ``(choice, confidence)`` with choice ``simple`` or ``complex``,
        or ``None`` when no router is configured or the router fails.
        """
        if not self.router_model or self.router_mode == "off":
            return None
        state = {
            "command": command,
            "assistant": ("Seda is a voice assistant on Windows. It has "
                          "local tools for apps, files, shell, timers and "
                          "media, and two chat models: a fast one and a "
                          "deep one."),
        }
        learned = []
        if self.memory is not None:
            learned = self.memory.examples(
                command,
                limit=int(self.brain.get("router_memory_examples", 6)))
            if learned:
                state["learned_routes"] = learned
                self.log(f"router: teaching {len(learned)} learned route(s)")
        instructions = (
            "How much reasoning and multi-step work does this command need? "
            "Choose simple only when one direct action or a short factual "
            "answer will finish it; otherwise choose complex.")
        if learned:
            instructions += (
                " The learned_routes in state are corrections from earlier "
                "requests. When the command is the same or very similar to "
                "one of them, follow that route.")
        payload = {
            "model": self.router_model,
            "state": state,
            "questions": {
                "complexity": {
                    "type": "choice",
                    "instructions": instructions,
                    "criteria": {
                        "simple": ("One direct action, one tool at most, or a "
                                   "short factual answer"),
                        "complex": ("Multiple steps, planning, synthesis, or "
                                    "several tool calls"),
                    },
                },
            },
        }
        try:
            parsed = self._post_json(
                self._systemone_endpoint(), payload,
                timeout=float(self.brain.get("router_timeout", 20)),
                retries=1)
            answer = (parsed.get("answers") or {}).get("complexity") or {}
            choice = str(answer.get("choice") or "").lower()
            if choice not in ("simple", "complex"):
                return None
            confidence = float(answer.get("confidence") or 0.0)
            usage = parsed.get("usage") or {}
            self.log(f"router: {choice} ({confidence:.2f}) "
                     f"in={usage.get('input_tokens', '?')}")
            return choice, confidence
        except Exception as exc:
            self.log(f"router: {exc}")
            return None
