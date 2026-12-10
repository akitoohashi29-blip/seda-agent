#!/usr/bin/env python3
"""Configuration for Siri Agent.

Defaults live here; an optional ``config.json`` next to this file can override
any of them. Secrets are never committed: put an API key in ``config.json``
(ignored by git) or in the ``SIRI_API_KEY`` environment variable. The legacy
``SEDA_API_KEY`` name is still accepted.
"""

from __future__ import annotations

import copy
import json
import os
from pathlib import Path
from urllib.parse import urlparse

BASE = Path(__file__).resolve().parent
CONFIG_PATH = BASE / "config.json"

DEFAULTS = {
    "hotkey": "`",              # agent mode
    "dictation_hotkey": "shift+`",  # plain typing/dictation mode
    "mutex": "Local\\SedaAgent",
    "wake_words": [
        "siri", "hey siri", "ok siri", "okay siri",
        "siry", "sirri", "siree", "seri", "sery",
        "سیری", "صیری", "هی سیری", "سیری جان",
    ],
    "brain": {
        "provider": "none",  # none | openai | ollama
        "base_url": "https://api.openai.com/v1",
        "model": "gpt-5.4-mini",       # deep tier
        "fast_model": "gpt-5.4-nano",  # quick tier
        "api_key": "",
        "api_key_env": "SIRI_API_KEY",
        "temperature": 0.2,
        "max_steps": 5,
        "fast_max_steps": 4,
        "timeout": 60,
        "proxy": "",  # empty = system proxy, "direct" = no proxy, or a URL
        "router_model": "",  # e.g. typesafe/jev-1.14
        "router_mode": "auto",  # auto/always = Jev first, off = LLM only
        "router_timeout": 20,
        "escalate_fast_errors": True,
    },
    "learning": {
        "enabled": True,
        "path": "task_memory.json",
        "max_tasks": 50,
        "match_confidence": 0.6,
        "catalog_size": 30,
        "answer_ttl_hours": 168,
    },
    "web": {
        "enabled": True,
        "browser": "auto",  # auto | msedge | chrome | chromium
        "browser_path": "",
        "headless": False,
        "profile": ".siri-browser",
        "memory_path": "site_memory.json",
        "timeout": 25,
        "text_chars": 6000,
        "max_elements": 80,
        "confirm_risky": True,
        "max_sites": 40,
        "max_recipes": 8,
    },
    "site_api": {
        "enabled": True,
        "path": "api_skills.json",  # optional extra site recipes
        "timeout": 20,
        "cache_seconds": 60,
        "max_results": 5,
        "max_chars": 3000,
        "proxy": "",  # empty = system, "direct" = none, or a proxy URL
        "insecure_ssl": False,
        "user_agent": "",
    },
    "tts": {
        "enabled": True,
        "engine": "auto",  # auto | kokoro | piper | edge | sapi
        "voice": "",  # SAPI last-resort voice; empty = pick a male voice
        "kokoro_dir": "models/kokoro",
        "kokoro_model": "kokoro-v1.0.onnx",
        "kokoro_voices": "voices-v1.0.bin",
        "kokoro_voice": "bm_fable",  # warm British male storyteller
        "kokoro_speed": 0.95,  # slightly slower and warmer
        "kokoro_lang": "en-gb",
        "kokoro_chunk_chars": 180,
        "piper_dir": "models/piper",
        "piper_voice_en": "en_US-joe-medium",
        "piper_voice_fa": "fa_IR-amir-medium",
        "persian_engine": "local",  # local = offline Piper; edge = online Iranian
        "piper_length_scale": 1.06,  # above 1 is slower and warmer
        "piper_noise_scale": 0.6,
        "piper_noise_w": 0.7,
        "piper_sentence_silence": 0.18,
        "piper_chunk_chars": 320,
        "edge_enabled": True,  # online fallback only when local fails
        "edge_voice_en": "en-GB-RyanNeural",
        "edge_voice_fa": "fa-IR-FaridNeural",
        "edge_rate": "-5%",
        "edge_pitch": "-1Hz",
        "edge_chunk_chars": 180,  # first audio starts before the full clip
        "edge_timeout": 8,
        "edge_retry_seconds": 120,  # wait before retrying a failed online voice
        "rate": 0,  # SAPI rate, or a speed tweak for Piper
        "volume": 100,
        "max_chars": 700,
        "speak_answers": True,
        "narrate_actions": True,  # short spoken updates while working
        "address_as": "",  # empty = no form of address
    },
    "stt": {
        "backend": "tinyasr",  # tinyasr | whisper
        "whisper_model": "small",
        "download_root": "models/whisper",
        "device": "cpu",
        "compute_type": "int8",
        "cpu_threads": 0,
        "language": "",  # empty = auto-detect English/Persian
        "beam_size": 5,
        "vad_filter": True,
        "local_files_only": False,
    },
    "agent": {
        "allow_shell": True,
        "confirm_shell": True,
        "confirm_write": True,
        "confirm_insert": True,
        "confirm_file_read": True,
        "read_only_commands": [
            "dir", "echo", "whoami", "hostname", "ipconfig", "ver",
            "type", "where", "tree", "systeminfo", "tasklist", "date",
            "time", "set",
        ],
        "timeout": 30,
        "max_output": 6000,
        "max_file_chars": 12000,
        "roots": ["~"],
        "history_turns": 8,
    },
    "ui": {
        "answer_hold_seconds": 9.0,
        "confirm_timeout": 60.0,
        "max_answer_lines": 12,
    },
}


def _merge(base, override):
    for key, value in (override or {}).items():
        if isinstance(value, dict) and isinstance(base.get(key), dict):
            _merge(base[key], value)
        else:
            base[key] = value
    return base


def load(path=None):
    """Load defaults merged with config.json and environment overrides."""
    cfg = copy.deepcopy(DEFAULTS)
    config_path = Path(path) if path else CONFIG_PATH
    if config_path.exists():
        try:
            data = json.loads(config_path.read_text(encoding="utf-8"))
            if isinstance(data, dict):
                _merge(cfg, data)
        except Exception as exc:  # keep the app usable with a broken config
            try:
                print(f"config: ignoring {config_path.name}: {exc}")
            except Exception:
                pass

    brain = cfg["brain"]
    env_key = os.environ.get(brain.get("api_key_env") or "SEDA_API_KEY")
    if not env_key:
        env_key = os.environ.get("SIRI_API_KEY")
    if not env_key:
        env_key = os.environ.get("SEDA_API_KEY")
    if env_key:
        brain["api_key"] = env_key
    for env_name, field in (
        ("SIRI_BRAIN_PROVIDER", "provider"),
        ("SIRI_BRAIN_BASE_URL", "base_url"),
        ("SIRI_BRAIN_MODEL", "model"),
        ("SIRI_BRAIN_FAST_MODEL", "fast_model"),
        ("SIRI_BRAIN_ROUTER_MODEL", "router_model"),
        ("SEDA_BRAIN_PROVIDER", "provider"),
        ("SEDA_BRAIN_BASE_URL", "base_url"),
        ("SEDA_BRAIN_MODEL", "model"),
        ("SEDA_BRAIN_FAST_MODEL", "fast_model"),
        ("SEDA_BRAIN_ROUTER_MODEL", "router_model"),
    ):
        value = os.environ.get(env_name)
        if value:
            brain[field] = value

    # A provider of "ollama" needs a local OpenAI-compatible endpoint.
    if brain.get("provider") == "ollama":
        brain.setdefault("base_url", "http://127.0.0.1:11434/v1")
        if "api.openai.com" in brain.get("base_url", ""):
            brain["base_url"] = "http://127.0.0.1:11434/v1"
    return cfg


def brain_ready(cfg):
    """True when the configured brain can be called."""
    brain = cfg.get("brain", {})
    provider = (brain.get("provider") or "none").lower()
    if provider == "none":
        return False
    if provider == "ollama":
        return bool(brain.get("base_url") and brain.get("model"))
    return bool(brain.get("api_key") and brain.get("base_url")
                and brain.get("model"))


def is_cloud(cfg):
    """True when tool output would be sent to a remote service."""
    brain = cfg.get("brain", {})
    provider = (brain.get("provider") or "none").lower()
    if provider == "none":
        return False
    host = (urlparse(brain.get("base_url") or "").hostname or "").lower()
    if host == "localhost" or host == "::1" or host.startswith("127."):
        return False
    return True


def masked_key(cfg):
    key = cfg.get("brain", {}).get("api_key") or ""
    if not key:
        return "(not set)"
    return key[:4] + "…" + key[-4:] if len(key) > 10 else "***"
