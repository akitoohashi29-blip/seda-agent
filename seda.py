#!/usr/bin/env python3
"""Siri Agent — on-device dictation plus a voice-driven assistant.

Hold the agent hotkey (default `` ` ``) and speak to give a command; no wake
word is required, although a leading "Siri" is still stripped if you say it.
Hold the dictation hotkey (default Shift+`` ` ``) to type the transcript at the
cursor instead. The agent runs local tools instantly and can use an
OpenAI-compatible brain (or Ollama) for free-form requests.

Usage:
    pythonw seda.py
    python seda.py --demo agent        # visual demo, no hotkey or model
    python seda.py --check-brain       # test the configured brain
    python seda.py --check-web         # test the browser tools
    python seda.py --check-api         # test Digikala and YouTube API skills
    python seda.py --selftest          # test files, shell, timers, TTS
"""

from __future__ import annotations

import argparse
import copy
import ctypes
import json
import sys
import threading
import time
from ctypes import wintypes as wt
from pathlib import Path

import keyboard
import numpy as np
import pyperclip
import sounddevice as sd

import site_api
import skills
import web
from agent import Agent
from config import brain_ready, is_cloud, load as load_config, masked_key
from intent import strip_wake
from llm import Brain, BrainError
from stt import WhisperSTT
from task_memory import TaskMemory
from tts import Speaker
from ui import GlassPopup

try:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    sys.stderr.reconfigure(encoding="utf-8", errors="replace")
except Exception:
    pass

# ---------------------------------------------------------------------------
# CONFIG
# ---------------------------------------------------------------------------
BASE = Path(__file__).resolve().parent
LOG_PATH = BASE / "seda-agent.log"
SAMPLE_RATE = 16000
THREADS = 4
BEAM = 1

cfg = load_config()


def hotkey_parts(value):
    return tuple(part.strip().lower()
                 for part in str(value or "").split("+") if part.strip())


KEY_PARTS = hotkey_parts(cfg.get("hotkey") or "`")
DICTATION_PARTS = hotkey_parts(cfg.get("dictation_hotkey", "shift+`"))

_kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
_kernel32.CreateMutexW.argtypes = [ctypes.c_void_p, wt.BOOL, wt.LPCWSTR]
_kernel32.CreateMutexW.restype = wt.HANDLE
_kernel32.CloseHandle.argtypes = [wt.HANDLE]
_kernel32.CloseHandle.restype = wt.BOOL
_INSTANCE_MUTEX = None
_log_lock = threading.Lock()


def log(message):
    line = time.strftime("%H:%M:%S") + "  " + str(message)
    try:
        print(line, flush=True)
    except Exception:
        pass
    try:
        with _log_lock:
            if LOG_PATH.exists() and LOG_PATH.stat().st_size > 512 * 1024:
                LOG_PATH.unlink()
            with LOG_PATH.open("a", encoding="utf-8") as handle:
                handle.write(line + "\n")
    except Exception:
        pass


def acquire_single_instance(name):
    """Return a mutex handle, or None when Siri Agent is already running."""
    handle = _kernel32.CreateMutexW(None, False, name)
    if not handle:
        return None
    if ctypes.get_last_error() == 183:  # ERROR_ALREADY_EXISTS
        _kernel32.CloseHandle(handle)
        return None
    return handle


DLL = BASE / "tinyasr.dll"
MODEL = BASE / "models" / "en-fa.tzf"
VAD = BASE / "models" / "silero_vad.onnx"


# ---------------------------------------------------------------------------
# tinyasr bindings
# ---------------------------------------------------------------------------
class Engine:
    def __init__(self):
        lib = ctypes.CDLL(str(DLL))
        lib.tinyasr_load.argtypes = [ctypes.c_char_p, ctypes.c_size_t,
                                     ctypes.c_char_p, ctypes.c_size_t,
                                     ctypes.c_void_p, ctypes.c_size_t]
        lib.tinyasr_load.restype = ctypes.c_void_p
        lib.tinyasr_set_threads.argtypes = [ctypes.c_void_p, ctypes.c_uint32]
        lib.tinyasr_session_new.argtypes = [ctypes.c_void_p, ctypes.c_char_p,
                                            ctypes.c_char_p, ctypes.c_void_p,
                                            ctypes.c_uint32, ctypes.c_int]
        lib.tinyasr_session_new.restype = ctypes.c_void_p
        lib.tinyasr_session_push.argtypes = [ctypes.c_void_p, ctypes.c_void_p,
                                             ctypes.c_size_t]
        lib.tinyasr_session_push.restype = ctypes.c_char_p
        lib.tinyasr_session_finish.argtypes = [ctypes.c_void_p]
        lib.tinyasr_session_finish.restype = ctypes.c_char_p
        lib.tinyasr_session_free.argtypes = [ctypes.c_void_p]
        lib.tinyasr_free.argtypes = [ctypes.c_void_p]
        self.lib = lib

        model_bytes = MODEL.read_bytes()
        vad_bytes = VAD.read_bytes()
        err = ctypes.create_string_buffer(512)
        self.models = lib.tinyasr_load(
            model_bytes, len(model_bytes), vad_bytes, len(vad_bytes),
            ctypes.cast(err, ctypes.c_void_p), len(err),
        )
        if not self.models:
            raise RuntimeError("tinyasr_load failed: " +
                               err.value.decode("utf-8", "replace"))
        lib.tinyasr_set_threads(self.models, THREADS)

    def new_session(self):
        return self.lib.tinyasr_session_new(self.models, b"", None, None, BEAM, 0)

    def push(self, session, audio):
        return parse_events(self.lib.tinyasr_session_push(
            session, audio.ctypes.data_as(ctypes.c_void_p), len(audio)))

    def finish(self, session):
        events = parse_events(self.lib.tinyasr_session_finish(session))
        self.lib.tinyasr_session_free(session)
        return events


def parse_events(raw):
    if not raw:
        return []
    try:
        data = json.loads(raw.decode("utf-8"))
    except Exception:
        return []
    return data if isinstance(data, list) else []


def join_words(words):
    out = ""
    for w in words or []:
        t = w.get("text", "") if isinstance(w, dict) else str(w)
        if out and t and not t.startswith(" ") and not out.endswith(" "):
            out += " "
        out += t
    return out.strip()


def apply_events(events, committed, open_words, tail_words):
    for ev in events:
        kind = ev.get("type")
        if kind == "commit":
            committed.extend(ev.get("words", []))
            open_words, tail_words = [], []
        elif kind == "partial":
            open_words = ev.get("open", [])
            tail_words = ev.get("tail", [])
        elif kind == "replace":
            committed[:] = ev.get("words", [])
    return committed, open_words, tail_words


# ---------------------------------------------------------------------------
# dictation state + session
# ---------------------------------------------------------------------------
class TranscriptState:
    def __init__(self):
        self.committed = []
        self.open = []
        self.tail = []

    def apply(self, events):
        self.committed, self.open, self.tail = apply_events(
            events, self.committed, self.open, self.tail)

    @property
    def text(self):
        return join_words(self.committed + self.open + self.tail)


engine = None
popup = None
speaker = None
agent = None
state = None
capturing = False
paused = False
stream = None
session = None
whisper_stt = None
stt_backend = "tinyasr"
worker_thread = None
audio_buffer = []
total_samples = 0
buffer_lock = threading.Lock()
stop_worker = threading.Event()
generation = 0
pasting = False
capture_mode = "agent"   # agent | dictation
capture_base = None
agent_busy = False
agent_cancel = None
agent_run_token = None


def audio_callback(indata, frames, time_info, status):
    global total_samples
    if capturing and not paused:
        with buffer_lock:
            audio_buffer.append(indata.copy())
            total_samples += frames


def take_audio():
    with buffer_lock:
        if not audio_buffer:
            return np.empty(0, dtype=np.float32)
        arr = np.concatenate(audio_buffer)
        audio_buffer.clear()
        return arr.flatten()


def whisper_active():
    return stt_backend == "whisper" and whisper_stt is not None


def worker(gen, sess):
    pending = np.empty(0, dtype=np.float32)
    while not stop_worker.wait(0.04):
        if gen != generation:
            return
        if paused:
            continue
        chunk = take_audio()
        if chunk.size:
            pending = np.concatenate([pending, chunk]) if pending.size else chunk
        if pending.size >= 1600:
            try:
                events = engine.push(sess, np.ascontiguousarray(pending,
                                                               dtype=np.float32))
                pending = np.empty(0, dtype=np.float32)
                state.apply(events)
                if gen == generation:
                    status = ("Agent…" if capture_mode == "agent"
                              else "Dictation…")
                    popup.text_update(state.text, status)
            except Exception as exc:
                log(f"stream error: {exc}")
    if pending.size:
        try:
            state.apply(engine.push(sess, np.ascontiguousarray(pending,
                                                               dtype=np.float32)))
        except Exception as exc:
            log(f"stream error: {exc}")


def deliver_text(text, gen):
    global pasting
    if gen != generation:
        return
    text = (text or "").strip()
    if not text:
        popup.hide()
        return
    log(f"Transcript ({capture_mode}): {text}")
    if capture_mode == "agent" and agent is not None:
        start_agent(text, force=True)
        return
    # Dictation mode always types at the cursor, even if the sentence starts
    # with a wake word.
    pyperclip.copy(text)
    time.sleep(0.15)
    pasting = True
    try:
        keyboard.send("ctrl+v")
    finally:
        pasting = False
    popup.done()


def finalize(audio, gen, sess):
    if gen != generation:
        return
    if audio.size:
        try:
            state.apply(engine.push(sess, np.ascontiguousarray(audio,
                                                               dtype=np.float32)))
        except Exception:
            pass
    if sess:
        state.apply(engine.finish(sess))
    deliver_text(state.text, gen)


def finalize_whisper(audio, gen):
    if gen != generation:
        return
    try:
        popup.text_update("Transcribing…", "Local Whisper")
    except Exception:
        pass
    try:
        text = whisper_stt.transcribe(audio)
    except Exception as exc:
        log(f"whisper error: {exc!r}")
        if gen == generation:
            popup.agent_finish(f"Local speech model failed:\n{exc}",
                               "STT error", 8.0, 5)
        return
    deliver_text(text, gen)


class AgentUI:
    """The agent's view of the pill for one run."""

    def __init__(self, popup_window, config, speaker_obj, cancel):
        self.popup = popup_window
        self.cfg = config
        self.speaker = speaker_obj
        self.cancel = cancel
        self.max_lines = int(config.get("ui", {}).get("max_answer_lines", 10))
        self.command = ""
        self.body = ""
        self.status = "Thinking…"
        self.answer_image = None

    def alive(self):
        return not self.cancel.is_set()

    def begin(self, body=""):
        self.command = body or ""
        self.body = self.command
        self.status = "Thinking…"

    def update(self, body="", status="Working…"):
        if not self.alive():
            return
        self.body = body or self.command
        self.status = status
        self.popup.agent_update(self.body, status, self.max_lines)

    def answer(self, text, status="Done", image=None, hold=None):
        if not self.alive():
            return
        text = str(text or "")
        self.body = text
        self.status = status
        self.answer_image = image
        if hold is None:
            base = float(self.cfg.get("ui", {}).get(
                "answer_hold_seconds", 9.0))
            hold = max(4.0, min(24.0, base + len(text) / 100.0))
            if status in ("Failed", "Brain error"):
                hold = max(hold, 8.0)
        self.popup.agent_finish(text, status, hold, self.max_lines, image)

    def speaking(self):
        """Called when the answer audio actually reaches the speakers."""
        if not self.alive():
            return
        self.popup.agent_update(self.body, "Speaking…", self.max_lines)

    def speech_done(self, grace=None):
        """Hold the card briefly after the voice finishes, then let it go."""
        if not self.alive():
            return
        if grace is None:
            grace = float(self.cfg.get("ui", {}).get(
                "answer_hold_seconds", 9.0))
            grace = max(1.6, min(4.0, grace * 0.3))
        self.status = "Done"
        self.popup.agent_finish(self.body, "Done", grace, self.max_lines,
                                self.answer_image)

    def confirm(self, prompt, detail):
        if not self.alive():
            return False
        body = prompt if not detail else f"{prompt}\n{detail}"
        self.popup.confirm(body, "Enter / Esc")
        answer = {"ok": False}
        done = threading.Event()

        def finish(ok):
            answer["ok"] = ok
            done.set()

        h_enter = keyboard.on_press_key("enter", lambda e: finish(True),
                                        suppress=True)
        h_esc = keyboard.on_press_key("esc", lambda e: finish(False),
                                      suppress=True)
        timeout = float(self.cfg.get("ui", {}).get("confirm_timeout", 60.0))
        deadline = time.monotonic() + timeout
        try:
            while not done.wait(0.1):
                if not self.alive() or time.monotonic() >= deadline:
                    break
        finally:
            for hook in (h_enter, h_esc):
                try:
                    keyboard.unhook(hook)
                except Exception:
                    pass
        if self.alive():
            self.popup.agent_update("", "Working…", self.max_lines)
        return answer["ok"]

    def insert(self, text):
        global pasting
        if not self.alive() or not text:
            return False
        pyperclip.copy(text)
        time.sleep(0.18)
        pasting = True
        try:
            keyboard.send("ctrl+v")
        finally:
            pasting = False
        return True

    def speak(self, text):
        if self.alive() and self.speaker is not None:
            try:
                self.speaker.say(text)
            except Exception as exc:
                log(f"tts: {exc}")


def notify_user(title, body):
    """Timer notifications; speech is handled by the caller."""
    if capturing or agent_busy or popup is None:
        return
    popup.agent_finish(str(body or title or "Timer"), "Timer", 9.0, 6)


def cancel_agent(hide=False):
    global agent_busy, agent_cancel, agent_run_token
    if speaker is not None:
        speaker.stop()
    if agent_cancel is not None:
        agent_cancel.set()
    agent_cancel = None
    agent_run_token = None
    agent_busy = False
    if hide and popup is not None:
        popup.hide()


def start_agent(text, force=False):
    global agent_busy, agent_cancel, agent_run_token
    cancel_agent(hide=False)
    cancel = threading.Event()
    token = object()
    agent_cancel = cancel
    agent_run_token = token
    agent_busy = True
    ui = AgentUI(popup, cfg, speaker, cancel)
    matched, command = strip_wake(text, cfg.get("wake_words", []))
    if not matched and force:
        command = str(text or "")
    ui.begin(command)
    popup.agent_show("Thinking…", command, ui.max_lines)

    def run():
        global agent_busy
        try:
            agent.handle(text, cancel, ui, force=force)
        except Exception as exc:
            log(f"agent: {exc}")
            if not cancel.is_set():
                ui.answer(f"Something went wrong: {exc}", "Failed")
        finally:
            if agent_run_token is token:
                agent_busy = False

    threading.Thread(target=run, daemon=True).start()


def start_recording(mode="agent"):
    global capturing, paused, stream, session, worker_thread, stop_worker
    global generation, total_samples, state, capture_mode
    if capturing:
        return
    capture_mode = mode if mode in ("agent", "dictation") else "agent"
    if speaker is not None:
        speaker.stop()
    if agent_busy:
        cancel_agent(hide=False)
    log(f"Opening microphone ... ({capture_mode})")
    generation += 1
    gen = generation
    paused = False
    state = TranscriptState()
    with buffer_lock:
        audio_buffer.clear()
        total_samples = 0
    try:
        session = None if whisper_active() else engine.new_session()
        stop_worker = threading.Event()
        stream = sd.InputStream(samplerate=SAMPLE_RATE, channels=1,
                                dtype="float32", callback=audio_callback)
        stream.start()
    except Exception as exc:
        log(f"microphone error: {exc!r}")
        try:
            popup.agent_finish(f"Could not open the microphone:\n{exc}",
                               "Failed", 9.0, 5)
        except Exception:
            pass
        return
    capturing = True
    popup.show()
    popup.text_update("", "Agent…" if capture_mode == "agent"
                      else "Dictation…")
    if session is None:
        worker_thread = None
        log("Listening ... (local Whisper)")
    else:
        worker_thread = threading.Thread(target=worker, args=(gen, session),
                                         daemon=True)
        worker_thread.start()
        log("Listening ...")


def stop_recording():
    global capturing, paused, stream, capture_base
    if not capturing:
        return
    capture_base = None
    gen = generation
    capturing = False
    paused = False
    stop_worker.set()
    stream.stop()
    stream.close()
    audio = take_audio()
    if worker_thread is not None:
        worker_thread.join(timeout=5)
    if total_samples < int(0.12 * SAMPLE_RATE):
        if session is not None:
            engine.lib.tinyasr_session_free(session)
        popup.hide()
        return
    if session is None:
        threading.Thread(target=finalize_whisper, args=(audio, gen),
                         daemon=True).start()
    else:
        threading.Thread(target=finalize, args=(audio, gen, session),
                         daemon=True).start()


def on_toggle():
    global paused
    if not capturing:
        return
    paused = not paused
    popup.set_paused(paused)


def on_stop_click():
    global generation
    if speaker is not None:
        speaker.stop()
    if agent_busy:
        cancel_agent(hide=True)
    elif capturing:
        stop_recording()
    else:
        generation += 1  # cancel a pending transcription
        popup.hide()


def _hotkey_mode(entries):
    """Pick the most specific matching hotkey: Shift+` beats plain `."""
    matches = []
    for parts, mode in entries:
        if all(keyboard.is_pressed(part) for part in parts[:-1]):
            matches.append((len(parts), mode))
    if not matches:
        return None
    return max(matches, key=lambda item: item[0])[1]


def _bind_hotkey(base, entries):
    def pressed(event):
        if pasting:
            return False
        if capturing and paused:
            on_toggle()
            return False
        mode = _hotkey_mode(entries)
        if mode is None:
            return False
        global capture_base
        try:
            start_recording(mode)
            if capturing:
                capture_base = base
        except Exception as exc:
            log(f"hotkey start failed: {exc!r}")
        return False

    def released(event):
        if pasting:
            return False
        if capturing and capture_base in (None, base):
            try:
                stop_recording()
            except Exception as exc:
                log(f"hotkey stop failed: {exc!r}")
        return False

    keyboard.on_press_key(base, pressed, suppress=True)
    keyboard.on_release_key(base, released, suppress=True)


def setup_hotkeys():
    groups = {}
    for parts, mode in ((KEY_PARTS, "agent"),
                        (DICTATION_PARTS, "dictation")):
        if parts:
            groups.setdefault(parts[-1], []).append((parts, mode))
    for base, entries in groups.items():
        _bind_hotkey(base, entries)


# ---------------------------------------------------------------------------
# demos, self test, brain check
# ---------------------------------------------------------------------------
def run_demo(kind):
    demo_popup = GlassPopup()
    demo_speaker = speaker

    def script():
        time.sleep(0.6)
        if kind == "agent":
            sample = "Siri, open Chrome"
            demo_popup.show()
            time.sleep(0.6)
            demo_popup.text_update(sample, "Agent…")
            time.sleep(0.9)
            demo_popup.agent_show("Thinking…", sample, 10)
            time.sleep(0.8)
            demo_popup.agent_update("Opening Chrome…", "Working…", 10)
            time.sleep(0.9)
            answer = "Chrome is opening. Anything else?"
            demo_popup.agent_finish(answer, "Done", 10.0, 10)
            if demo_speaker is not None:
                demo_speaker.say(answer)
            time.sleep(9.0)
        elif kind == "dictation":
            demo_popup.show()
            time.sleep(0.7)
            demo_popup.text_update(
                "A live dictation preview with a Persian word: سلام.",
                "Listening...")
            time.sleep(6.0)
        elif kind == "confirm":
            sample = "Siri, run ipconfig"
            demo_popup.agent_show("Thinking…", sample, 10)
            time.sleep(0.7)
            demo_popup.confirm("Run this command?\nipconfig", "Enter / Esc")
            time.sleep(6.0)
        elif kind == "rtl":
            answer = "فایل‌ها را باز کردم. هر چیز دیگری لازم داری؟"
            demo_popup.agent_show("Done", answer, 6)
            demo_popup.agent_finish(answer, "Done", 9.0, 6)
            if demo_speaker is not None:
                demo_speaker.say(answer)
            time.sleep(9.0)
        elif kind == "tts":
            answer = "Siri is online. Hold the key and speak after my name."
            demo_popup.agent_show("Ready", answer, 6)
            demo_popup.agent_finish(answer, "Done", 8.0, 6)
            if demo_speaker is not None:
                demo_speaker.say(answer)
            time.sleep(8.0)
        try:
            ctypes.windll.user32.PostMessageW(demo_popup._hwnd, 0x0010, 0, 0)
        except Exception:
            pass

    threading.Thread(target=script, daemon=True).start()
    demo_popup.run()
    if demo_speaker is not None:
        demo_speaker.close()


def run_selftest():
    import shutil
    import skills

    root = Path.home() / "SiriAgentTest"
    shutil.rmtree(root, ignore_errors=True)
    root.mkdir(parents=True, exist_ok=True)
    seen = {"notify": [], "said": []}
    ctx = skills.Context(
        cfg,
        confirm=lambda title, detail: True,
        notify=lambda title, body: seen["notify"].append((title, body)),
        speak=lambda text: seen["said"].append(text),
        insert=lambda text: True,
        log=log,
        cloud=False,
    )

    results = []

    def check(name, result):
        ok = not str(result).startswith("ERROR:")
        print(("PASS" if ok else "FAIL"), name, "->",
              str(result).replace("\n", " | ")[:240])
        results.append(ok)

    path = root / "hello.txt"
    check("write_file", skills.execute(
        "write_file", {"path": str(path), "content": "hello from Siri"}, ctx))
    check("read_file", skills.execute(
        "read_file", {"path": str(path)}, ctx))
    check("list_dir", skills.execute(
        "list_dir", {"path": str(root)}, ctx))
    check("run_shell", skills.execute(
        "run_shell", {"command": "echo hello"}, ctx))
    check("datetime", skills.execute(
        "get_datetime", {"kind": "time"}, ctx))
    check("speak", skills.execute("speak", {"text": "test"}, ctx))
    check("timer", skills.execute(
        "set_timer", {"seconds": 1, "label": "self test"}, ctx))
    time.sleep(1.6)
    check("timer_fired", "ok" if seen["notify"] else "ERROR: no notification")
    shutil.rmtree(root, ignore_errors=True)
    if speaker is not None and speaker.enabled:
        speaker.say("Siri self test finished.")
        time.sleep(9)
    print("SELFTEST", "PASS" if all(results) else "FAIL")
    return all(results)


def check_brain():
    brain_cfg = cfg["brain"]
    print(f"provider : {brain_cfg.get('provider')}")
    print(f"deep     : {brain_cfg.get('model')}")
    print(f"fast     : {brain_cfg.get('fast_model') or '(same as deep)'}")
    print(f"router   : {brain_cfg.get('router_model') or '(LLM only)'}")
    print(f"base_url : {brain_cfg.get('base_url')}")
    print(f"api key  : {masked_key(cfg)}")
    print(f"cloud    : {is_cloud(cfg)}")
    if not brain_ready(cfg):
        print("Brain is not configured. Set brain.provider/base_url/model in "
              "config.json and an API key, or use Ollama.")
        return 1
    client = Brain(cfg, log=log)
    learn_cfg = cfg.get("learning", {})
    tasks = None
    if learn_cfg.get("enabled", True):
        raw = str(learn_cfg.get("path") or "task_memory.json")
        path = Path(raw)
        if not path.is_absolute():
            path = BASE / path
        tasks = TaskMemory(path, log=log,
                           max_tasks=int(learn_cfg.get("max_tasks", 50)))
    code = 0
    try:
        print("Deep OK  :", client.ping(model=client.deep_model))
    except BrainError as exc:
        print("Deep FAIL:", exc)
        code = 1
    if client.fast_model and client.fast_model != client.deep_model:
        try:
            print("Fast OK  :", client.ping(model=client.fast_model))
        except BrainError as exc:
            print("Fast FAIL:", exc)
            code = 1
    if client.router_enabled:
        catalog = tasks.catalog(
            limit=int(learn_cfg.get("catalog_size", 30))) if tasks else []
        decision = client.decide(
            "compare these files and write a report", catalog)
        if decision:
            print(f"Router OK: task={decision['task']} "
                  f"({decision['confidence']:.2f}) "
                  f"complexity={decision['complexity']} "
                  f"({decision['complexity_confidence']:.2f})")
        else:
            print("Router UNSURE: Jev did not answer; the fast model will run.")
    if tasks is not None:
        print(f"learned  : {tasks.count()} task(s) in {tasks.path.name}")
    return code


def check_api():
    site_cfg = cfg.get("site_api", {})
    print(f"enabled  : {site_cfg.get('enabled', True)}")
    print(f"recipes  : {site_cfg.get('path') or 'api_skills.json'}")
    print(f"proxy    : {site_cfg.get('proxy') or '(system)'}")
    if not site_cfg.get("enabled", True):
        print("Site API skills are disabled in config.json.")
        return 0
    count = len(site_api.TOOL_INDEX)
    print(f"skills   : {count} action(s)")
    if not count:
        print("No site API skills were loaded.")
        return 1
    ok = site_api.check(cfg, log=print)
    print("API CHECK", "PASS" if ok else "FAIL")
    return 0 if ok else 1


def check_web():
    import shutil
    import tempfile

    web_cfg = cfg.get("web", {})
    print(f"enabled  : {web_cfg.get('enabled', True)}")
    print(f"browser  : {web_cfg.get('browser', 'auto')}")
    if not web_cfg.get("enabled", True):
        print("Web control is disabled in config.json.")
        return 0
    if not web.is_available():
        print("Playwright is missing. Run:")
        print("  .venv\\Scripts\\python -m pip install -r requirements.txt")
        return 1
    check_cfg = copy.deepcopy(cfg)
    profile = tempfile.mkdtemp(prefix="siri-web-check-")
    check_cfg.setdefault("web", {})["profile"] = profile
    browser = web.Browser(check_cfg, log=print)
    try:
        result = browser.call("navigate", url="https://example.com")
        lines = [line for line in result.splitlines() if line.strip()]
        print("Web OK   :", " | ".join(lines[:3])[:300])
    except Exception as exc:
        print("Web FAIL :", exc)
        return 1
    finally:
        browser.close()
        shutil.rmtree(profile, ignore_errors=True)
    return 0


# ---------------------------------------------------------------------------
def main():
    global cfg, engine, popup, speaker, agent, KEY_PARTS, DICTATION_PARTS
    global _INSTANCE_MUTEX, stt_backend, whisper_stt

    parser = argparse.ArgumentParser(description="Siri Agent")
    parser.add_argument("--demo", nargs="?", const="agent",
                        choices=["agent", "confirm", "rtl", "tts", "dictation"],
                        help="show a visual demo without the hotkey")
    parser.add_argument("--hotkey",
                        help="override the agent hotkey, e.g. ctrl+`")
    parser.add_argument("--dictation-hotkey",
                        help="override the typing hotkey, e.g. shift+`")
    parser.add_argument("--mutex", help="override the single-instance mutex")
    parser.add_argument("--no-tts", action="store_true",
                        help="disable text-to-speech")
    parser.add_argument("--check-brain", action="store_true",
                        help="test the configured model and exit")
    parser.add_argument("--check-web", action="store_true",
                        help="test the controlled browser and exit")
    parser.add_argument("--check-api", action="store_true",
                        help="test the fast site API skills and exit")
    parser.add_argument("--download-stt", action="store_true",
                        help="download the local Whisper model and exit")
    parser.add_argument("--selftest", action="store_true",
                        help="test tools and TTS, then exit")
    parser.add_argument("--ask", metavar="TEXT",
                        help="run one agent request, then exit")
    args = parser.parse_args()

    cfg = load_config()
    skills.configure_site_api(cfg, log=log)
    if args.no_tts:
        cfg["tts"]["enabled"] = False
    if args.hotkey:
        cfg["hotkey"] = args.hotkey
    if args.dictation_hotkey is not None:
        cfg["dictation_hotkey"] = args.dictation_hotkey
    if args.mutex:
        cfg["mutex"] = args.mutex
    KEY_PARTS = hotkey_parts(cfg.get("hotkey") or "`")
    DICTATION_PARTS = hotkey_parts(
        cfg.get("dictation_hotkey", "shift+`"))

    if args.download_stt:
        download_cfg = copy.deepcopy(cfg)
        download_cfg["stt"]["local_files_only"] = False
        try:
            stt = WhisperSTT(download_cfg, log=log)
        except Exception as exc:
            print(f"Whisper setup failed: {exc}")
            return 1
        print(f"Whisper {stt.name} is ready in {stt.root}")
        return 0

    if args.check_brain:
        return check_brain()

    if args.check_web:
        return check_web()

    if args.check_api:
        return check_api()

    speaker = Speaker(cfg, log=log)
    if args.selftest:
        ok = False
        try:
            ok = run_selftest()
        finally:
            speaker.close()
        return 0 if ok else 1

    if args.demo:
        run_demo(args.demo)
        return 0

    if args.ask:
        popup = GlassPopup()
        globals()["agent"] = Agent(cfg, speaker=speaker, notify=notify_user,
                                   log=log)
        if agent.learning is not None:
            log(f"tasks: {agent.learning.count()} learned")

        def watch():
            deadline = time.monotonic() + 45
            idle_since = None
            while time.monotonic() < deadline:
                if agent_busy:
                    idle_since = None
                elif idle_since is None:
                    idle_since = time.monotonic()
                elif time.monotonic() - idle_since > 8:
                    break
                time.sleep(0.2)
            cancel_agent(hide=False)
            try:
                ctypes.windll.user32.PostMessageW(popup._hwnd, 0x0010, 0, 0)
            except Exception:
                pass

        log(f"ask: {args.ask}")
        start_agent(args.ask, force=True)
        threading.Thread(target=watch, daemon=True).start()
        popup.run()
        speaker.close()
        web.shutdown()
        return 0

    _INSTANCE_MUTEX = acquire_single_instance(cfg.get("mutex")
                                             or "Local\\SedaAgent")
    if _INSTANCE_MUTEX is None:
        log("Siri Agent is already running.")
        return 0

    log("Siri Agent starting")
    log(f"brain: {cfg['brain'].get('provider')} "
        f"ready={brain_ready(cfg)} model={cfg['brain'].get('model')}")
    log(f"tts: {speaker.describe()}")
    log(f"wake words: {', '.join(cfg.get('wake_words', []))}")
    agent_key = "+".join(KEY_PARTS)
    dictation_key = "+".join(DICTATION_PARTS)
    log(f"agent hotkey: {agent_key}")
    log(f"dictation hotkey: {dictation_key or 'disabled'}")
    if cfg.get("web", {}).get("enabled", True):
        log("web: " + ("ready when first used" if web.is_available()
                       else "Playwright is not installed"))
    else:
        log("web: disabled")
    if cfg.get("site_api", {}).get("enabled", True):
        log(f"site api: {len(site_api.TOOL_INDEX)} action(s) ready")
    else:
        log("site api: disabled")

    stt_backend = (cfg.get("stt", {}).get("backend") or "tinyasr").lower()
    if stt_backend not in ("tinyasr", "whisper"):
        log(f"stt: unknown backend {stt_backend!r}; using tinyasr")
        stt_backend = "tinyasr"
    if stt_backend == "whisper":
        try:
            whisper_stt = WhisperSTT(cfg, log=log)
        except Exception as exc:
            whisper_stt = None
            stt_backend = "tinyasr"
            log(f"stt: {exc}; using bundled tinyasr")
    log(f"stt: {stt_backend}"
        + (f" ({whisper_stt.name})" if whisper_stt is not None else ""))

    engine = Engine()
    log("Engine ready (en-fa).")
    popup = GlassPopup(on_toggle=on_toggle, on_stop=on_stop_click)
    agent = Agent(cfg, speaker=speaker, notify=notify_user, log=log)
    if agent.learning is not None:
        log(f"tasks: {agent.learning.count()} learned")
    if agent.sites is not None:
        log(f"sites: {agent.sites.count()} learned")

    setup_hotkeys()

    ready = f"Ready. Hold {agent_key} to talk to Siri"
    if dictation_key:
        ready += f"; hold {dictation_key} to dictate."
    else:
        ready += "."
    log(ready)
    try:
        popup.run()
    except KeyboardInterrupt:
        pass
    finally:
        keyboard.unhook_all()
        web.shutdown()
        speaker.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
