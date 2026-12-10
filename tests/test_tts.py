#!/usr/bin/env python3
"""Tests for voice selection and speech cleanup."""

from __future__ import annotations

import os
import sys
import tempfile
import threading
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import tts  # noqa: E402


class VoiceTests(unittest.TestCase):
    def test_language_picks_male_piper_voice(self):
        cfg = {
            "piper_voice_en": "en_US-joe-medium",
            "piper_voice_fa": "fa_IR-amir-medium",
        }
        self.assertEqual(
            tts.piper_voice_for("Search Digikala for S22", cfg),
            "en_US-joe-medium")
        self.assertEqual(
            tts.piper_voice_for("سلام، حال شما چطور است؟", cfg),
            "fa_IR-amir-medium")

    def test_default_voices(self):
        self.assertEqual(tts.piper_voice_for("hello", {}),
                         "en_US-joe-medium")
        self.assertEqual(tts.piper_voice_for("سلام", {}),
                         "fa_IR-amir-medium")

    def test_persian_engine_defaults_to_local(self):
        self.assertEqual(tts.persian_engine({}), "local")
        self.assertEqual(
            tts.persian_engine({"persian_engine": "edge"}), "edge")
        self.assertEqual(
            tts.persian_engine({"persian_engine": "piper"}), "local")
        self.assertEqual(
            tts.persian_engine({"persian_engine": "nonsense"}), "local")

    def _speaker(self, **cfg):
        speaker = object.__new__(tts.Speaker)
        speaker.cfg = {"persian_engine": "edge", **cfg}
        speaker.engine = "auto"
        speaker.edge_enabled = True
        speaker._edge_retry_at = 0.0
        speaker._warned_edge = False
        speaker._warned_fa = False
        speaker._stop = threading.Event()
        speaker.voices = []
        speaker.log = lambda *_: None
        speaker._kokoro_configured = lambda: False
        speaker._kokoro_failed = True
        speaker.has_persian_voice = lambda: False
        speaker._piper_for = lambda text: ("fa_IR-amir-medium", "model")
        return speaker

    def test_persian_tries_edge_before_local_piper(self):
        speaker = self._speaker()
        calls = []
        speaker._speak_edge = lambda text, **_: calls.append(("edge", text))
        speaker._speak_piper = lambda text, choice, **_: calls.append(
            ("piper", text))
        speaker._speak_sapi = lambda text, **_: calls.append(("sapi", text))

        speaker._speak("سلام، قربان.")
        self.assertEqual(calls, [("edge", "سلام، قربان.")])

    def test_persian_falls_back_to_piper_when_edge_fails(self):
        speaker = self._speaker()
        calls = []

        def fail(text, **_):
            raise RuntimeError("offline")

        speaker._speak_edge = fail
        speaker._speak_piper = lambda text, choice, **_: calls.append(
            ("piper", text))
        speaker._speak_sapi = lambda text, **_: calls.append(("sapi", text))

        speaker._speak("سلام، قربان.")
        self.assertEqual(calls, [("piper", "سلام، قربان.")])

    def test_local_persian_engine_skips_edge_first(self):
        speaker = self._speaker(persian_engine="local")
        calls = []
        speaker._speak_edge = lambda text, **_: calls.append(("edge", text))
        speaker._speak_piper = lambda text, choice, **_: calls.append(
            ("piper", text))

        speaker._speak("سلام، قربان.")
        self.assertEqual(calls, [("piper", "سلام، قربان.")])

    def test_dominant_script_chooses_the_voice(self):
        self.assertFalse(tts.is_rtl(
            "I'm searching Digikala for اس ۲۵ اولترا, sir."))
        self.assertTrue(tts.is_rtl("قیمت S25 Ultra را پیدا کردم."))
        self.assertTrue(tts.is_rtl(
            "قیمت Samsung Galaxy S25 Ultra 5G را بگو."))
        self.assertTrue(tts.is_rtl(
            "قیمت Samsung Galaxy S25 Ultra 5G 512GB Titanium Gray را بگو."))
        self.assertTrue(tts.is_rtl("S25 Ultra را باز کن."))
        self.assertFalse(tts.is_rtl("I'm opening گوشی for you, sir."))
        self.assertFalse(tts.is_rtl(""))
        self.assertEqual(
            tts.piper_voice_for(
                "I'm searching Digikala for اس ۲۵ اولترا, sir.", {}),
            "en_US-joe-medium")

    def test_speed_is_gentle_and_bounded(self):
        base = {"piper_length_scale": 1.06}
        self.assertAlmostEqual(tts.piper_speed(base), 1.06)
        self.assertLess(tts.piper_speed({**base, "rate": 5}), 1.06)
        self.assertGreater(tts.piper_speed({**base, "rate": -5}), 1.06)
        self.assertGreaterEqual(tts.piper_speed({**base, "rate": 99}), 0.7)
        self.assertLessEqual(tts.piper_speed({**base, "rate": -99}), 1.5)

    def test_clean_for_speech(self):
        self.assertEqual(
            tts.clean_for_speech("**Done** — see [the page](https://x.test)"),
            "Done — see the page")
        self.assertEqual(tts.clean_for_speech(""), "")

    def test_speech_text_keeps_both_scripts(self):
        text = "I found the قیمت for you"
        self.assertEqual(tts.speech_text(text), text)

    def test_mixed_line_splits_by_voice(self):
        segments = tts.speech_segments("I found the قیمت for it.")
        self.assertEqual([text for text, _ in segments],
                         ["I found the", "قیمت", "for it."])
        self.assertEqual([rtl for _, rtl in segments],
                         [False, True, False])

    def test_mostly_persian_line_stays_whole(self):
        text = "قیمت Samsung Galaxy S25 Ultra را دیدم."
        self.assertEqual(tts.speech_segments(text), [(text, True)])

    def test_mixed_line_uses_each_voice(self):
        speaker = self._speaker()
        speaker._kokoro_failed = False
        speaker._kokoro_configured = lambda: True
        calls = []
        speaker._speak_kokoro = lambda text, **_: calls.append(("en", text))
        speaker._speak_edge = lambda text, **_: calls.append(("fa", text))
        speaker._speak("I found the قیمت for it.")
        self.assertEqual(calls, [("en", "I found the"), ("fa", "قیمت"),
                                 ("en", "for it.")])

    def test_kokoro_defaults_are_warm(self):
        self.assertEqual(tts.kokoro_voice({}), "bm_fable")
        self.assertAlmostEqual(tts.kokoro_speed({}), 0.95)
        self.assertLessEqual(tts.kokoro_speed({"kokoro_speed": 9}), 1.3)
        self.assertGreaterEqual(tts.kokoro_speed({"kokoro_speed": 0}), 0.7)

    def test_chunks_stay_small_and_in_order(self):
        text = ("First sentence here. Second sentence is a bit longer! "
                "Third one? And a fourth one to make it longer. ") * 3
        chunks = tts.speech_chunks(text, 80)
        self.assertGreater(len(chunks), 1)
        self.assertTrue(all(len(chunk) <= 80 for chunk in chunks))
        self.assertEqual(" ".join(chunks), " ".join(text.split()))

    def test_chunks_split_long_sentences(self):
        text = "word " * 60
        chunks = tts.speech_chunks(text, 80)
        self.assertTrue(all(len(chunk) <= 80 for chunk in chunks))
        self.assertEqual(" ".join(chunks), " ".join(text.split()))

    def test_play_chunks_keeps_order_and_cleans_up(self):
        speaker = object.__new__(tts.Speaker)
        speaker._stop = threading.Event()
        speaker.log = lambda *_: None
        played = []
        made = []

        def play(path):
            played.append(Path(path).read_text(encoding="utf-8"))

        def synth(chunk):
            fd, path = tempfile.mkstemp(prefix="seda-test-", suffix=".wav")
            os.close(fd)
            Path(path).write_text(chunk, encoding="utf-8")
            made.append(path)
            return path

        speaker._play_file = play
        text = ("The first sentence is reasonably long now. "
                "The second sentence is equally long as well. "
                "The third sentence closes the little test.")
        expected = tts.speech_chunks(text, 80)
        self.assertGreater(len(expected), 1)
        speaker._play_chunks(text, 80, synth)

        self.assertEqual(played, expected)
        self.assertTrue(made)
        self.assertTrue(all(not Path(path).exists() for path in made))


if __name__ == "__main__":
    unittest.main()
