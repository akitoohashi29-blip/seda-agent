#!/usr/bin/env python3
"""Text-to-speech with local neural voices and graceful fallbacks.

English answers use Kokoro, a natural-sounding local British male voice.
Persian answers use Edge's Iranian Persian voice (online), with Piper's local
Persian model as the offline fallback. Windows SAPI is the last resort.
"""

from __future__ import annotations

import base64
import io
import os
import queue
import re
import subprocess
import tempfile
import threading
import time
import wave
from pathlib import Path

RTL_RE = re.compile("[\u0590-\u08ff\ufb1d-\ufdff\ufe70-\ufefc]")
FA_DIGIT_RE = re.compile("[\u06f0-\u06f9\u0660-\u0669]")
LATIN_RE = re.compile(r"[A-Za-z]")
# Persian-only letters and common words. A Persian function word is a strong
# signal even when a long Latin model name dominates the character count.
FA_MARK_RE = re.compile(r"[پچژگکی]")
FA_STRONG_RE = re.compile(
    r"(?:^|[\s،,.!?؟])(?:را|است|هست|کن|کنم|کنید|می|نمی|این|آن|برای|از|به|"
    r"با|که|چه|چی|بگو|بخوان)(?=$|[\s،,.!?؟])")
FA_WORD_RE = re.compile(
    r"(?:^|[\s،,.!?؟])(?:قیمت|گوشی|لطفا|قربان)(?=$|[\s،,.!?؟])")
CREATE_NO_WINDOW = 0x08000000
BASE = Path(__file__).resolve().parent
DEFAULT_PIPER_DIR = BASE / "models" / "piper"
DEFAULT_KOKORO_DIR = BASE / "models" / "kokoro"


def is_rtl(text):
    """Pick the language a mixed line is mostly in.

    A Persian sentence with a long Latin product name should still use the
    Persian voice, while an English line with a short Persian brand name stays
    English. Common Persian words and Persian-only letters make the call.
    """
    text = text or ""
    rtl = len(RTL_RE.findall(text))
    latin = len(LATIN_RE.findall(text))
    if not rtl:
        return False
    if not latin:
        return True
    if rtl >= 4 and FA_STRONG_RE.search(text):
        return True
    if (FA_MARK_RE.search(text) or FA_WORD_RE.search(text)) and rtl >= 2:
        return rtl * 3 >= latin
    return rtl > latin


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


def speech_text(text):
    """Clean markdown and URLs before the text reaches a voice."""
    return clean_for_speech(text)


def _has_rtl_letters(text):
    return any(RTL_RE.match(ch) and ch.isalpha() for ch in (text or ""))


def speech_segments(text):
    """Split a mixed line into runs for the matching voice.

    A Persian word inside an English sentence is unreadable to the English
    voice, and an English brand name inside Persian usually sounds fine on the
    Persian voice. So a mostly-English line is grouped into English and Persian
    word runs, each spoken by its own voice; a mostly-Persian line stays whole.
    """
    text = (text or "").strip()
    if not text:
        return []
    if is_rtl(text) or not _has_rtl_letters(text):
        return [(text, is_rtl(text))]

    merged = []
    for part in re.split(r"(\s+)", text):
        if not part:
            continue
        if part.isspace():
            if merged:
                merged[-1][0] += part
            continue
        if _has_rtl_letters(part) or FA_DIGIT_RE.search(part):
            rtl = True
        elif LATIN_RE.search(part):
            rtl = False
        else:
            # Numbers and punctuation belong to whatever came before.
            if merged:
                merged[-1][0] += part
            else:
                merged.append([part, False])
            continue
        if merged and merged[-1][1] == rtl:
            merged[-1][0] += part
        else:
            merged.append([part, rtl])

    pieces = [(piece.strip(), rtl) for piece, rtl in merged if piece.strip()]
    return pieces or [(text, False)]


def speech_chunks(text, limit=240):
    """Split speech into sentence-sized pieces so playback starts sooner."""
    text = re.sub(r"\s+", " ", text or "").strip()
    if not text:
        return []
    limit = max(80, int(limit))
    if len(text) <= limit:
        return [text]

    chunks = []
    current = ""
    for sentence in re.split(r"(?<=[.!?…؟])\s+", text):
        sentence = sentence.strip()
        if not sentence:
            continue
        if len(sentence) > limit:
            words = sentence.split()
            piece = ""
            for word in words:
                if not piece:
                    piece = word
                elif len(piece) + len(word) + 1 <= limit:
                    piece += " " + word
                else:
                    if current:
                        chunks.append(current)
                        current = ""
                    chunks.append(piece)
                    piece = word
            sentence = piece
        if not sentence:
            continue
        if len(current) + len(sentence) + 1 <= limit:
            current = f"{current} {sentence}".strip()
        else:
            if current:
                chunks.append(current)
            current = sentence
    if current:
        chunks.append(current)
    return chunks


def piper_voice_for(text, cfg):
    """Pick the male Piper voice that matches the answer language."""
    key = "piper_voice_fa" if is_rtl(text) else "piper_voice_en"
    default = "fa_IR-amir-medium" if key == "piper_voice_fa" \
        else "en_US-joe-medium"
    return str(cfg.get(key) or default).strip() or default


def persian_engine(cfg):
    """Return 'edge' for the online Iranian voice or 'local' for Piper."""
    value = str((cfg or {}).get("persian_engine") or "local").strip().lower()
    return "edge" if value in ("edge", "online") else "local"


def piper_speed(cfg):
    """Map the SAPI-style rate setting onto Piper's length scale."""
    try:
        base = float(cfg.get("piper_length_scale", 1.06) or 1.06)
    except (TypeError, ValueError):
        base = 1.06
    try:
        rate = float(cfg.get("rate", 0) or 0)
    except (TypeError, ValueError):
        rate = 0.0
    return max(0.7, min(1.5, base * (1.0 - rate * 0.04)))


def kokoro_voice(cfg):
    return str(cfg.get("kokoro_voice") or "bm_fable").strip() or "bm_fable"


def kokoro_speed(cfg):
    try:
        value = float(cfg.get("kokoro_speed", 0.95) or 0.95)
    except (TypeError, ValueError):
        value = 0.95
    return max(0.7, min(1.3, value))


class Speaker:
    def __init__(self, config, log=None):
        self.cfg = config.get("tts", {})
        self.log = log or (lambda *_: None)
        self.enabled = bool(self.cfg.get("enabled", True)) and \
            os.name == "nt"
        self.voices = []
        self.voice = (self.cfg.get("voice") or "").strip()
        self.engine = str(self.cfg.get("engine") or "auto").strip().lower()
        if self.engine not in ("auto", "kokoro", "piper", "edge", "sapi"):
            self.engine = "auto"

        self.piper_dir = self._dir("piper_dir", DEFAULT_PIPER_DIR)
        self.kokoro_dir = self._dir("kokoro_dir", DEFAULT_KOKORO_DIR)
        self.kokoro_model = self.kokoro_dir / str(
            self.cfg.get("kokoro_model") or "kokoro-v1.0.onnx")
        self.kokoro_voices = self.kokoro_dir / str(
            self.cfg.get("kokoro_voices") or "voices-v1.0.bin")
        self.edge_enabled = bool(self.cfg.get("edge_enabled", True))

        self._queue = queue.Queue()
        self._proc = None
        self._lock = threading.Lock()
        self._stop = threading.Event()
        self._warned_fa = False
        self._warned_edge = False
        self._edge_retry_at = 0.0

        self._piper = None
        self._piper_voices = {}
        self._piper_missing = set()
        self._piper_ready = self._provider_allowed("piper") and \
            self._load_piper()

        self._kokoro = None
        self._kokoro_lock = threading.Lock()
        self._kokoro_failed = False

        if self.enabled:
            self.voices = self._list_voices()
            if not self.voice:
                self.voice = self._pick_voice()
            if self._kokoro_configured():
                threading.Thread(target=self._load_kokoro,
                                 daemon=True).start()
            threading.Thread(target=self._worker, daemon=True).start()

    # -- setup ------------------------------------------------------------
    def _dir(self, key, default):
        path = Path(str(self.cfg.get(key) or default))
        return path if path.is_absolute() else BASE / path

    def _provider_allowed(self, name):
        return self.engine == "auto" or self.engine == name

    def _edge_ready(self):
        return self._provider_allowed("edge") and self.edge_enabled and \
            time.monotonic() >= self._edge_retry_at

    def _edge_failed(self, exc):
        try:
            wait = float(self.cfg.get("edge_retry_seconds", 120) or 120)
        except (TypeError, ValueError):
            wait = 120.0
        self._edge_retry_at = time.monotonic() + max(10.0, wait)
        if not self._warned_edge:
            self._warned_edge = True
            self.log(f"tts: online voice unavailable: {exc}")

    def _kokoro_configured(self):
        return self._provider_allowed("kokoro") and \
            self.kokoro_model.is_file() and self.kokoro_voices.is_file()

    def _load_piper(self):
        try:
            from piper_tts import PiperVoice, SynthesisConfig
        except Exception as exc:
            if self.engine == "piper":
                self.log(f"tts: Piper is not installed: {exc}")
            return False

        names = (os.path.basename(str(self.cfg.get("piper_voice_en")
                                      or "en_US-joe-medium")),
                 os.path.basename(str(self.cfg.get("piper_voice_fa")
                                      or "fa_IR-amir-medium")))
        if not any((self.piper_dir / f"{name}.onnx").is_file()
                   for name in names):
            if self.engine == "piper":
                self.log(f"tts: no Piper voices in {self.piper_dir}")
            return False
        self._piper = (PiperVoice, SynthesisConfig)
        return True

    def _load_kokoro(self):
        if self._kokoro is not None or self._kokoro_failed:
            return
        with self._kokoro_lock:
            if self._kokoro is not None or self._kokoro_failed:
                return
            if not self._kokoro_configured():
                self._kokoro_failed = True
                if self.engine == "kokoro":
                    self.log(f"tts: no Kokoro model in {self.kokoro_dir}")
                return
            try:
                from kokoro_onnx import Kokoro
                started = time.monotonic()
                self.log(f"tts: loading Kokoro {kokoro_voice(self.cfg)}")
                self._kokoro = Kokoro(str(self.kokoro_model),
                                      str(self.kokoro_voices))
                self.log("tts: Kokoro ready "
                         f"({time.monotonic() - started:.1f}s)")
            except Exception as exc:
                self._kokoro_failed = True
                self.log(f"tts: Kokoro unavailable: {exc}")

    # -- voices -----------------------------------------------------------
    def _piper_for(self, text):
        if not self._piper_ready or self._piper is None:
            return None
        name = piper_voice_for(text, self.cfg)
        if name in self._piper_missing:
            return None
        model = self.piper_dir / f"{name}.onnx"
        if not model.is_file():
            self._piper_missing.add(name)
            self.log(f"tts: Piper voice missing: {model.name}")
            return None
        return name, model

    def _piper_voice(self, name, model):
        voice = self._piper_voices.get(name)
        if voice is None:
            self.log(f"tts: loading Piper voice {name}")
            voice = self._piper[0].load(str(model))
            self._piper_voices[name] = voice
            self.log(f"tts: Piper voice ready: {name}")
        return voice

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
                   ("david", "mark", "guy", "ryan", "christopher", "george")):
                return name
        return self.voices[0][0] if self.voices else ""

    def has_persian_voice(self):
        return any(culture.lower().startswith("fa")
                   for _, culture in self.voices)

    def describe(self):
        if not self.enabled:
            return "off"
        parts = []
        fa_edge = persian_engine(self.cfg) == "edge" and \
            self._provider_allowed("edge") and self.edge_enabled
        if self._kokoro_configured():
            parts.append(f"kokoro {kokoro_voice(self.cfg)}")
        if fa_edge:
            voice = self.cfg.get("edge_voice_fa") or "fa-IR-FaridNeural"
            parts.append(f"edge {voice} (Persian)")
        if self._piper_ready:
            en = self.cfg.get("piper_voice_en") or "en_US-joe-medium"
            fa = self.cfg.get("piper_voice_fa") or "fa_IR-amir-medium"
            suffix = " (fallback)" if fa_edge else ""
            parts.append(f"piper {en} / {fa}{suffix}")
        if self._provider_allowed("edge") and self.edge_enabled and \
                not fa_edge:
            parts.append("edge fallback")
        if self.voices:
            parts.append(f"sapi {self.voice or 'default'}")
        return " + ".join(parts) or "no voice"

    # -- speaking ---------------------------------------------------------
    def can_speak(self, text):
        if not self.enabled:
            return False
        segments = speech_segments(text)
        return bool(segments) and all(
            self._can_speak_lang(segment, rtl)
            for segment, rtl in segments)

    def _can_speak_lang(self, text, rtl):
        if not rtl and self._kokoro_configured() and \
                not self._kokoro_failed:
            return True
        if rtl and persian_engine(self.cfg) == "edge" and self._edge_ready():
            return True
        if self._piper_for(text) is not None:
            return True
        if self._edge_ready():
            return True
        if rtl:
            return self.has_persian_voice()
        return bool(self.voices)

    def say(self, text, on_chunk=None, on_done=None):
        if not self.enabled:
            if on_done is not None:
                on_done()
            return
        text = speech_text(text)
        if not text:
            if on_done is not None:
                on_done()
            return
        max_chars = int(self.cfg.get("max_chars", 700))
        if len(text) > max_chars:
            cut = text[:max_chars]
            stop = max(cut.rfind(". "), cut.rfind("! "), cut.rfind("? "))
            text = cut[:stop + 1] if stop > max_chars * 0.5 else cut + "…"
        if not self.can_speak(text):
            if is_rtl(text) and not self._warned_fa:
                self._warned_fa = True
                self.log("tts: no Persian voice available; showing the "
                         "answer without speaking it.")
            if on_done is not None:
                on_done()
            return
        self._stop.clear()
        self._queue.put((text, on_chunk, on_done))

    def _worker(self):
        while True:
            item = self._queue.get()
            if item is None:
                return
            if isinstance(item, str):
                text, on_chunk, on_done = item, None, None
            else:
                text, on_chunk, on_done = item
            try:
                self._speak(text, on_chunk=on_chunk)
            except Exception as exc:
                self.log(f"tts: {exc}")
            finally:
                if on_done is not None:
                    try:
                        on_done()
                    except Exception as exc:
                        self.log(f"tts: progress callback failed: {exc}")

    def _speak(self, text, on_chunk=None):
        if self._stop.is_set():
            return

        segments = speech_segments(text)
        if len(segments) > 1:
            for segment, rtl in segments:
                if self._stop.is_set():
                    return
                self._speak_lang(segment, rtl, on_chunk=on_chunk)
            return
        segment, rtl = segments[0] if segments else (text, is_rtl(text))
        self._speak_lang(segment, rtl, on_chunk=on_chunk)

    def _speak_lang(self, text, rtl, on_chunk=None):
        if self._stop.is_set():
            return

        if rtl and persian_engine(self.cfg) == "edge" and self._edge_ready():
            try:
                self._speak_edge(text, on_chunk=on_chunk)
                return
            except Exception as exc:
                self._edge_failed(exc)

        if not rtl and self._kokoro_configured() and \
                not self._kokoro_failed:
            try:
                self._speak_kokoro(text, on_chunk=on_chunk)
                return
            except Exception as exc:
                self.log(f"tts: Kokoro failed: {exc}; trying a fallback")

        choice = self._piper_for(text)
        if choice is not None:
            try:
                self._speak_piper(text, choice, on_chunk=on_chunk)
                return
            except Exception as exc:
                self.log(f"tts: Piper failed: {exc}; trying a fallback")

        if self._edge_ready():
            try:
                self._speak_edge(text, on_chunk=on_chunk)
                return
            except Exception as exc:
                self._edge_failed(exc)

        if rtl:
            if self.has_persian_voice():
                self._speak_sapi(text, on_chunk=on_chunk)
            elif not self._warned_fa:
                self._warned_fa = True
                self.log("tts: no Persian voice available; showing the "
                         "answer without speaking it.")
            return
        if self.voices:
            self._speak_sapi(text, on_chunk=on_chunk)

    def _volume(self):
        try:
            return max(0.0, min(1.0,
                                float(self.cfg.get("volume", 100)) / 100.0))
        except (TypeError, ValueError):
            return 1.0

    def _speak_kokoro(self, text, on_chunk=None):
        self._load_kokoro()
        if self._kokoro is None:
            raise RuntimeError("Kokoro is not loaded")
        import numpy as np

        name = kokoro_voice(self.cfg)
        speed = kokoro_speed(self.cfg)
        lang = str(self.cfg.get("kokoro_lang") or "en-gb")
        volume = self._volume()
        limit = int(self.cfg.get("kokoro_chunk_chars", 180))

        def synth(chunk):
            started = time.monotonic()
            samples, rate = self._kokoro.create(
                chunk, voice=name, speed=speed, lang=lang)
            if volume < 1.0:
                samples = np.clip(np.asarray(samples, dtype=np.float32) *
                                  volume, -1.0, 1.0)
            self.log(f"tts: kokoro {name} "
                     f"({time.monotonic() - started:.1f}s)")
            return self._write_wav(samples, rate)

        self._play_chunks(text, limit, synth, on_chunk=on_chunk)

    def _speak_piper(self, text, choice, on_chunk=None):
        name, model = choice
        voice = self._piper_voice(name, model)
        syn = self._piper[1](
            volume=max(0.05, self._volume()),
            length_scale=piper_speed(self.cfg),
            noise_scale=float(self.cfg.get("piper_noise_scale", 0.6)),
            noise_w_scale=float(self.cfg.get("piper_noise_w", 0.7)),
            sentence_silence=float(
                self.cfg.get("piper_sentence_silence", 0.18)),
        )
        limit = int(self.cfg.get("piper_chunk_chars", 320))

        def synth(chunk):
            fd, path = tempfile.mkstemp(prefix="seda-tts-", suffix=".wav")
            os.close(fd)
            try:
                with wave.open(path, "wb") as wav:
                    voice.synthesize_wav(chunk, wav, syn_config=syn)
                self.log(f"tts: piper {name}")
                return path
            except Exception:
                self._remove(path)
                raise

        self._play_chunks(text, limit, synth, on_chunk=on_chunk)

    def _play_chunks(self, text, limit, synth, on_chunk=None):
        """Synthesize the next chunk while the current one is playing."""
        chunks = speech_chunks(text, limit)
        if not chunks:
            return
        upcoming = synth(chunks[0])
        try:
            for index in range(len(chunks)):
                if self._stop.is_set():
                    return
                current = upcoming
                upcoming = None
                if on_chunk is not None:
                    try:
                        on_chunk(index, chunks[index], len(chunks))
                    except Exception as exc:
                        self.log(f"tts: progress callback failed: {exc}")
                player = threading.Thread(target=self._play_file,
                                          args=(current,), daemon=True)
                player.start()
                failed = False
                try:
                    if index + 1 < len(chunks):
                        upcoming = synth(chunks[index + 1])
                except Exception as exc:
                    failed = True
                    self.log(f"tts: could not prepare the next sentence: {exc}")
                finally:
                    player.join()
                    self._remove(current)
                if failed or self._stop.is_set():
                    return
        finally:
            if upcoming:
                self._remove(upcoming)

    def _write_wav(self, samples, rate):
        import numpy as np

        pcm = np.clip(np.asarray(samples, dtype=np.float32) * 32767.0,
                      -32768, 32767).astype(np.int16)
        fd, path = tempfile.mkstemp(prefix="seda-tts-", suffix=".wav")
        os.close(fd)
        try:
            with wave.open(path, "wb") as wav:
                wav.setnchannels(1)
                wav.setsampwidth(2)
                wav.setframerate(int(rate))
                wav.writeframes(pcm.tobytes())
        except Exception:
            self._remove(path)
            raise
        return path

    @staticmethod
    def _remove(path):
        try:
            os.remove(path)
        except OSError:
            pass

    def _speak_edge(self, text, on_chunk=None):
        import asyncio
        import edge_tts
        import soundfile as sf

        voice = str(self.cfg.get("edge_voice_fa" if is_rtl(text)
                                 else "edge_voice_en")
                    or ("fa-IR-FaridNeural" if is_rtl(text)
                        else "en-GB-RyanNeural"))
        rate = str(self.cfg.get("edge_rate") or "-5%")
        pitch = str(self.cfg.get("edge_pitch") or "-1Hz")
        timeout = float(self.cfg.get("edge_timeout", 8) or 8)
        volume = self._volume()
        limit = int(self.cfg.get("edge_chunk_chars", 180))

        def synth(chunk):
            async def fetch():
                audio = bytearray()
                comm = edge_tts.Communicate(chunk, voice, rate=rate,
                                            pitch=pitch)
                async for item in comm.stream():
                    if item["type"] == "audio":
                        audio.extend(item["data"])
                return bytes(audio)

            started = time.monotonic()
            data = asyncio.run(asyncio.wait_for(
                fetch(), timeout=max(3.0, timeout)))
            if not data:
                raise RuntimeError("no audio returned")
            samples, rate_hz = sf.read(io.BytesIO(data), dtype="float32")
            if getattr(samples, "ndim", 1) > 1:
                samples = samples.mean(axis=1)
            if volume < 1.0:
                samples = samples * volume
            self.log(f"tts: edge {voice} "
                     f"({time.monotonic() - started:.1f}s)")
            return self._write_wav(samples, rate_hz)

        self._play_chunks(text, limit, synth, on_chunk=on_chunk)

    def _play_file(self, path):
        if self._stop.is_set():
            return
        import winsound
        winsound.PlaySound(path, winsound.SND_FILENAME)

    def _speak_sapi(self, text, on_chunk=None):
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
        self._stop.set()
        if os.name == "nt":
            try:
                import winsound
                winsound.PlaySound(None, 0)
            except Exception:
                pass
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
