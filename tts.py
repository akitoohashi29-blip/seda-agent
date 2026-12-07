#!/usr/bin/env python3
"""Offline text-to-speech through Windows SAPI.

Uses the voices installed in Windows, so no network and no extra package.
Persian text is only spoken when a Persian voice is installed; otherwise the
answer is shown in the pill (add a Persian voice in Windows Settings to hear
it).
"""

from __future__ import annotations

import base64
import os
import queue
import re
import subprocess
import threading

RTL_RE = re.compile("[\u0590-\u08ff\ufb1d-\ufdff\ufe70-\ufefc]")
CREATE_NO_WINDOW = 0x08000000


def is_rtl(text):
    return bool(RTL_RE.search(text or ""))


def clean_for_speech(text):
    text = text or ""
    text = re.sub(r"```.*?```", " ", text, flags=re.S)
    text = re.sub(r"`([^`]*)`", r"\1", text)
    text = re.sub(r"!\[[^\]]*\]\([^)]*\)", " ", text)
    text = re.sub(r"\[([^\]]+)\]\([^)]*\)", r"\1", text)
    text = re.sub(r"[*_#>]+", " ", text)
    text = re.sub(r"https?://\S+", "link", text)
    text = re.sub(r"\s+", " ", text).strip()
    return text


class Speaker:
    def __init__(self, config, log=None):
        self.cfg = config.get("tts", {})
        self.log = log or (lambda *_: None)
        self.enabled = bool(self.cfg.get("enabled", True)) and \
            os.name == "nt"
        self.voices = []
        self.voice = (self.cfg.get("voice") or "").strip()
        self._queue = queue.Queue()
        self._proc = None
        self._lock = threading.Lock()
        self._warned_fa = False
        if self.enabled:
            self.voices = self._list_voices()
            if not self.voice:
                self.voice = self._pick_voice()
            threading.Thread(target=self._worker, daemon=True).start()

    # -- voices -----------------------------------------------------------
    def _list_voices(self):
        script = ("Add-Type -AssemblyName System.Speech; "
                  "(New-Object System.Speech.Synthesis.SpeechSynthesizer)"
                  ".GetInstalledVoices() | ForEach-Object { "
                  "$_.VoiceInfo.Name + '|' + $_.VoiceInfo.Culture.Name }")
        try:
            proc = subprocess.run(
                ["powershell", "-NoProfile", "-NonInteractive", "-Command",
                 script], capture_output=True, text=True, timeout=15,
                creationflags=CREATE_NO_WINDOW)
            voices = []
            for line in (proc.stdout or "").splitlines():
                if "|" in line:
                    name, culture = line.split("|", 1)
                    voices.append((name.strip(), culture.strip()))
            return voices
        except Exception as exc:
            self.log(f"tts: could not list voices: {exc}")
            return []

    def _pick_voice(self):
        for name, _ in self.voices:
            low = name.lower()
            if any(brand in low for brand in
                   ("zira", "aria", "jenny", "samantha")):
                return name
        return self.voices[0][0] if self.voices else ""

    def has_persian_voice(self):
        return any(culture.lower().startswith("fa")
                   for _, culture in self.voices)

    # -- speaking ---------------------------------------------------------
    def say(self, text):
        if not self.enabled:
            return
        text = clean_for_speech(text)
        if not text:
            return
        max_chars = int(self.cfg.get("max_chars", 700))
        if len(text) > max_chars:
            cut = text[:max_chars]
            stop = max(cut.rfind(". "), cut.rfind("! "), cut.rfind("? "))
            text = cut[:stop + 1] if stop > max_chars * 0.5 else cut + "…"
        if is_rtl(text) and not self.has_persian_voice():
            if not self._warned_fa:
                self._warned_fa = True
                self.log("tts: no Persian voice installed; showing the answer "
                         "without speaking it.")
            return
        self._queue.put(text)

    def _worker(self):
        while True:
            text = self._queue.get()
            if text is None:
                return
            try:
                self._speak(text)
            except Exception as exc:
                self.log(f"tts: {exc}")

    def _speak(self, text):
        payload = base64.b64encode(text.encode("utf-8")).decode("ascii")
        voice = (self.voice or "").replace("'", "''")
        rate = int(self.cfg.get("rate", 0))
        volume = int(self.cfg.get("volume", 100))
        script = (
            "Add-Type -AssemblyName System.Speech; "
            "$s = New-Object System.Speech.Synthesis.SpeechSynthesizer; "
            f"$s.Rate = {rate}; $s.Volume = {volume}; "
            "$s.SetOutputToDefaultAudioDevice(); "
            f"if ('{voice}' -ne '') {{ try {{ $s.SelectVoice('{voice}') }} "
            "catch {} }; "
            f"$t = [Text.Encoding]::UTF8.GetString("
            f"[Convert]::FromBase64String('{payload}')); "
            "$s.Speak($t); $s.Dispose()")
        with self._lock:
            self._proc = subprocess.Popen(
                ["powershell", "-NoProfile", "-NonInteractive", "-Command",
                 script], stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL, creationflags=CREATE_NO_WINDOW)
            proc = self._proc
        try:
            proc.wait()
        finally:
            with self._lock:
                if self._proc is proc:
                    self._proc = None

    def stop(self):
        while True:
            try:
                self._queue.get_nowait()
            except queue.Empty:
                break
        with self._lock:
            if self._proc is not None:
                try:
                    self._proc.terminate()
                except Exception:
                    pass
                self._proc = None

    def close(self):
        self.stop()
        self._queue.put(None)
