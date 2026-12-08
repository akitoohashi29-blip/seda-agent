#!/usr/bin/env python3
"""Optional local speech-to-text with faster-whisper.

The bundled tinyasr engine is the default: it is tiny, streams partial text,
and supports English and Persian. This module adds a stronger local Whisper
model for machines that can spare ~0.5-1.6 GB and want better accuracy.

No audio leaves the machine. The model is downloaded once from Hugging Face
and then loaded from ``models/whisper``.
"""

from __future__ import annotations

import time
from pathlib import Path

BASE = Path(__file__).resolve().parent


class STTUnavailable(RuntimeError):
    pass


class WhisperSTT:
    def __init__(self, config, log=None):
        self.cfg = config.get("stt", {})
        self.log = log or (lambda *_: None)
        try:
            from faster_whisper import WhisperModel
        except Exception as exc:
            raise STTUnavailable(
                "faster-whisper is not installed; run "
                "pip install -r requirements-stt.txt") from exc

        self.name = str(self.cfg.get("whisper_model") or "small")
        root = Path(self.cfg.get("download_root") or "models/whisper")
        if not root.is_absolute():
            root = BASE / root
        root.mkdir(parents=True, exist_ok=True)
        self.root = root

        device = str(self.cfg.get("device") or "cpu")
        compute = str(self.cfg.get("compute_type") or "int8")
        threads = int(self.cfg.get("cpu_threads") or 0)
        started = time.monotonic()
        try:
            self.model = WhisperModel(
                self.name,
                device=device,
                compute_type=compute,
                download_root=str(root),
                local_files_only=bool(self.cfg.get("local_files_only", False)),
                cpu_threads=threads,
                num_workers=1,
            )
        except Exception as exc:
            raise STTUnavailable(f"could not load Whisper {self.name}: {exc}") from exc
        self.log(f"whisper {self.name} loaded in "
                 f"{time.monotonic() - started:.1f}s ({device}/{compute})")

    def transcribe(self, audio):
        """Return plain text for a mono float32 16 kHz numpy array."""
        import numpy as np

        audio = np.ascontiguousarray(audio, dtype=np.float32).flatten()
        if audio.size == 0:
            return ""
        language = str(self.cfg.get("language") or "").strip() or None
        started = time.monotonic()
        segments, info = self.model.transcribe(
            audio,
            language=language,
            beam_size=int(self.cfg.get("beam_size", 5)),
            vad_filter=bool(self.cfg.get("vad_filter", True)),
            condition_on_previous_text=False,
        )
        parts = []
        for segment in segments:
            text = (segment.text or "").strip()
            if text:
                parts.append(text)
        elapsed = time.monotonic() - started
        self.log(f"whisper: {audio.size / 16000.0:.1f}s audio in {elapsed:.1f}s"
                 f" (lang={getattr(info, 'language', '?')})")
        return " ".join(parts).strip()
