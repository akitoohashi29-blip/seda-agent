#!/usr/bin/env python3
"""End-to-end checks for spoken action updates."""

from __future__ import annotations

import sys
import threading
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import agent  # noqa: E402
import config  # noqa: E402


class FakeSpeaker:
    def __init__(self):
        self.lines = []

    def say(self, text):
        self.lines.append(text)

    def stop(self):
        pass


class FakeUI:
    def __init__(self):
        self.answers = []

    def update(self, body="", status="Working…"):
        pass

    def answer(self, text, status="Done", image=None):
        self.answers.append((text, status))

    def confirm(self, prompt, detail=""):
        return True

    def insert(self, text):
        return True


class AgentNarrationTests(unittest.TestCase):
    def _agent(self, speaker):
        cfg = config.load()
        cfg["learning"]["enabled"] = False
        cfg["web"]["enabled"] = False
        cfg["tts"].update({
            "speak_answers": True,
            "narrate_actions": True,
            "address_as": "sir",
        })
        return agent.Agent(cfg, speaker=speaker, log=lambda *_: None)

    def test_fast_search_speaks_update_then_price(self):
        speaker = FakeSpeaker()
        ui = FakeUI()
        worker = self._agent(speaker)
        with mock.patch.object(
                agent, "fast_site_command",
                return_value=("digikala_search", {"query": "S25 Ultra"})), \
                mock.patch.object(
                    agent.skills, "execute",
                    return_value="S25 Ultra — price: 1,000,000 toman"), \
                mock.patch.object(agent.pictures, "card_image",
                                  return_value=None):
            worker.handle("search digikala for S25 Ultra",
                          threading.Event(), ui, force=True)

        self.assertEqual(speaker.lines, [
            "I'm searching Digikala for S25 Ultra, sir.",
            "Here's the price, sir. The details are on the screen.",
        ])
        self.assertEqual(ui.answers[0][1], "Done")

    def test_narration_can_be_switched_off(self):
        speaker = FakeSpeaker()
        ui = FakeUI()
        worker = self._agent(speaker)
        worker.cfg["tts"]["narrate_actions"] = False
        with mock.patch.object(
                agent, "fast_site_command",
                return_value=("digikala_search", {"query": "S25 Ultra"})), \
                mock.patch.object(
                    agent.skills, "execute",
                    return_value="S25 Ultra — price: 1,000,000 toman"), \
                mock.patch.object(agent.pictures, "card_image",
                                  return_value=None):
            worker.handle("search digikala for S25 Ultra",
                          threading.Event(), ui, force=True)

        self.assertEqual(speaker.lines, [
            "Here's the price, sir. The details are on the screen.",
        ])

    def test_long_conversational_answer_is_spoken_in_full(self):
        speaker = FakeSpeaker()
        worker = self._agent(speaker)
        long_answer = ("This is a longer conversational answer. " * 10).strip()
        worker._finish_hint = ""
        self.assertEqual(worker._spoken_answer(long_answer), long_answer)
        self.assertEqual(
            worker._spoken_answer(long_answer, silent=True),
            "Done, sir. The result is on the screen.")

    def test_page_completion_does_not_replace_an_answer(self):
        speaker = FakeSpeaker()
        worker = self._agent(speaker)
        worker._finish_hint = "page"
        worker._canned = False
        answer = "The price is 1,000,000 toman."
        self.assertEqual(worker._spoken_answer(answer), answer)
        worker._canned = True
        self.assertEqual(worker._spoken_answer(answer),
                         "It's open and ready on your PC, sir.")

    def test_search_results_are_spoken_instead_of_a_generic_line(self):
        speaker = FakeSpeaker()
        worker = self._agent(speaker)
        worker._finish_hint = "search"
        worker._canned = True
        answer = "The best result is a review of the S25 Ultra."
        self.assertEqual(worker._spoken_answer(answer), answer)


if __name__ == "__main__":
    unittest.main()
