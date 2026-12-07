# Seda Agent

Seda Agent is the voice-command edition of [Seda](https://github.com/akitoohashi29-blip/seda):
the same tiny glass pill, the same hold-to-talk hotkey, and the same Persian +
English dictation — plus a wake word, text-to-speech, local computer tools, and
an optional model brain for free-form requests.

Hold the hotkey and speak normally to dictate. Start the sentence with **Seda**
(or **صدا**) to give the assistant a command instead.

![Seda Agent card](docs/screenshot-agent.png)

![Seda dictation pill](docs/screenshot-dictation.png)

## What is new

- **Wake word routing** — "Seda, open Chrome" is an agent command; everything
  else is pasted as dictation, exactly as before.
- **Local tools, no model required** — open apps and sites, web search, timers,
  media/volume keys, clipboard, files, and PowerShell.
- **Optional brain** — any OpenAI-compatible chat API (OpenAI, OpenRouter,
  DeepSeek, Groq, LM Studio…) or a local Ollama server. The model can call the
  same local tools.
- **Text-to-speech** — answers are spoken with the Windows SAPI voices already
  installed. No cloud TTS, no extra package.
- **Confirmation card** — shell commands, file writes, insertions, and sharing
  a file with a cloud model wait for **Enter** to approve or **Esc** to cancel.
- **Still focus-safe** — the pill uses a no-activate window, so the app you are
  working in keeps keyboard focus.

## Requirements

- Windows 10 or 11, 64-bit
- Python 3.12, 64-bit
- A microphone
- ~40 MB for the bundled speech model and engine
- A brain is optional: an API key **or** [Ollama](https://ollama.com/) locally

The original Seda can stay installed. Seda Agent is a separate app with its own
folder, mutex (`Local\SedaAgent`), and log file, so the two can run side by side
on different hotkeys.

## Setup

```powershell
git clone https://github.com/akitoohashi29-blip/seda-agent.git
cd seda-agent
py -3.12 -m venv .venv
.venv\Scripts\python -m pip install -r requirements.txt
.venv\Scripts\pythonw seda.py
```

Or double-click `start.bat` after creating the virtual environment.

On first start the app runs with `provider: "none"`: dictation and all local
tools work, but free-form questions get a short "add a brain" notice.

## Usage

- **Hold `` ` ``** and speak.
- Release to finish.
- If the transcript starts with a wake word, the agent handles it. Otherwise
  the text is pasted at the cursor, exactly like the original Seda.
- In agent mode the card shows a sparkle and the current step. The red stop
  button cancels the run. Pressing the hotkey again starts a new request.
- Confirmation cards listen for **Enter / Esc** while they are visible.
- The wake word only counts at the beginning of the utterance. A dictated
  sentence that starts with "Seda" is treated as a command; the original Seda
  app is still the right tool for that exact case.

### Example commands

```text
Seda, open Chrome
Seda, open the calculator
Seda, open example.com
Seda, search for the weather in Tehran
Seda, set a timer for 5 minutes
Seda, what time is it
Seda, read notes.txt
Seda, list my Downloads folder
Seda, write hello world to notes.txt
Seda, run ipconfig
Seda, copy the meeting is at five
Seda, what's on the clipboard
Seda, next track
Seda, volume up
Seda, mute
Seda, open C:\Users\You\notes.txt
```

Persian works with the same wake word list:

```text
صدا، ساعت چنده
صدا، تاریخ امروز
صدا، کروم را باز کن
صدا، برو به example.com
صدا، تایمر ۵ دقیقه
صدا، فایل notes.txt را بخوان
صدا، پوشه Downloads را نشان بده
صدا، صدای موسیقی را کم کن
صدا، بی صدا
```

Anything the offline parser does not recognise goes to the brain, if one is
configured. With `provider: "none"` the card lists what works locally.

## Add a brain

Copy `config.example.json` to `config.json` (it is git-ignored) and edit the
`brain` block. Do not commit API keys.

### OpenAI or any compatible API

```json
{
  "brain": {
    "provider": "openai",
    "base_url": "https://api.openai.com/v1",
    "model": "gpt-4o-mini",
    "api_key": "sk-..."
  }
}
```

Prefer keeping the key out of the file:

```powershell
setx SEDA_API_KEY "sk-..."   # new terminals
```

The app also reads `SEDA_BRAIN_PROVIDER`, `SEDA_BRAIN_BASE_URL`, and
`SEDA_BRAIN_MODEL`. Works with OpenRouter, DeepSeek, Groq, LM Studio, and other
servers that implement `/chat/completions` with tool calling.

### Ollama (fully local)

```powershell
ollama pull llama3.1
ollama serve
```

```json
{
  "brain": {
    "provider": "ollama",
    "base_url": "http://127.0.0.1:11434/v1",
    "model": "llama3.1"
  }
}
```

Use a model that supports tool calling (for example `llama3.1` or `qwen2.5`).

Check the connection without starting the hotkey:

```powershell
.venv\Scripts\python seda.py --check-brain
```

## Tools

| Tool | What it does | Confirmation |
| --- | --- | --- |
| `open_app` | Open an installed app by name | — |
| `open_url` | Open an http(s) page | — |
| `web_search` | Open a DuckDuckGo search (it cannot read the results) | — |
| `media` | Play/pause, next/previous, mute, volume | — |
| `set_timer` | Timer that notifies and speaks | — |
| `clipboard` | Read or write the clipboard | — |
| `get_datetime` | Local date and time | — |
| `read_file` | Read a text file under the allowed folders | Only when a cloud brain will receive it |
| `list_dir` | List a folder | — |
| `write_file` | Create/overwrite a text file | Always; existing files get a `.bak` |
| `open_path` | Open a file or folder | — |
| `run_shell` | Run PowerShell in the allowed folders | Non-read-only commands |
| `insert_text` | Paste text at the cursor | Always |
| `speak` | Say a line with SAPI | — |

File access is sandboxed to `agent.roots` (default: your home folder). Paths
outside those folders are refused. Shell commands run with a timeout, capped
output, and a read-only allow-list for commands that do not need confirmation.

## Safety and privacy

- **Dictation is offline.** Audio and transcripts never leave the machine.
- **Local tools are offline.** With `provider: "none"`, nothing is sent to a
  network service at all.
- **A cloud brain receives the request.** With a remote provider, the spoken
  command, a short conversation history, and tool results (including file
  contents the user approved) are sent to that API. Use Ollama for a fully
  local assistant. Any `localhost` / `127.0.0.1` endpoint, including LM Studio,
  is treated as local and does not trigger cloud file-sharing prompts.
- **Dangerous actions ask first.** The confirmation card suppresses Enter/Esc
  globally only while it is visible, and the app never activates its window.
- **No auto-run on start.** Seda Agent only acts after you hold the hotkey and
  speak.
- **Stop is always available.** The red stop button cancels the current request
  and stops speech. Starting a new dictation also cancels the previous run.

## Configuration

`config.json` is optional; defaults live in `config.py`. Copy
`config.example.json` as a starting point.

| Key | Default | Notes |
| --- | --- | --- |
| `hotkey` | `` ` `` | Use `ctrl+shift+f9` style for side-by-side testing |
| `wake_words` | `seda`, `hey seda`, `صدا`, … | Matched at the start of the utterance |
| `brain.provider` | `none` | `none`, `openai`, or `ollama` |
| `brain.base_url` | OpenAI | Any OpenAI-compatible `/v1` endpoint |
| `brain.model` | `gpt-4o-mini` | Must support tool calling for free-form actions |
| `brain.api_key` | empty | Prefer `SEDA_API_KEY` |
| `brain.temperature` | `0.2` | |
| `brain.max_steps` | `5` | Tool-call rounds per request |
| `brain.timeout` | `60` | Seconds per HTTP request |
| `tts.enabled` | `true` | Windows SAPI only |
| `tts.voice` | auto | A voice name from Windows, e.g. `Microsoft Zira Desktop` |
| `tts.rate` | `0` | SAPI rate, roughly -10…10 |
| `tts.volume` | `100` | 0…100 |
| `tts.max_chars` | `700` | Longer answers are trimmed for speech |
| `tts.speak_answers` | `true` | Speak local and model answers |
| `agent.allow_shell` | `true` | Disable to remove shell access entirely |
| `agent.confirm_shell` | `true` | |
| `agent.confirm_write` | `true` | |
| `agent.confirm_insert` | `true` | |
| `agent.confirm_file_read` | `true` | Cloud brain only |
| `agent.read_only_commands` | `dir`, `ipconfig`, … | Auto-approved only when the brain is local |
| `agent.timeout` | `30` | Shell timeout, seconds |
| `agent.max_output` | `6000` | Shell output cap |
| `agent.max_file_chars` | `12000` | File content cap |
| `agent.roots` | `["~"]` | Allowed folders for file tools |
| `agent.history_turns` | `8` | Conversation messages sent to the brain |
| `ui.answer_hold_seconds` | `9.0` | Base time the answer stays on screen |
| `ui.confirm_timeout` | `60.0` | Confirmation auto-cancels after this |
| `ui.max_answer_lines` | `10` | Card height cap |

## Text-to-speech

TTS uses the voices installed in Windows through `System.Speech`, so it works
offline and adds no dependency. Seda Agent prefers natural voices such as Zira,
Aria, or Jenny when present.

Persian text is only spoken when a Persian voice is installed. Otherwise the
answer is shown on screen without speech. To add voices, open **Settings →
Time & language → Speech → Add voices** (availability depends on the Windows
edition). You can pin a voice with `tts.voice`.

## Command line

```powershell
.venv\Scripts\python seda.py                     # normal run
.venv\Scripts\python seda.py --check-brain       # test the configured model
.venv\Scripts\python seda.py --selftest          # test tools, timer, and TTS
.venv\Scripts\python seda.py --ask "Seda, what time is it"  # one request, then exit
.venv\Scripts\python seda.py --demo agent        # visual demo, no hotkey
.venv\Scripts\python seda.py --demo confirm
.venv\Scripts\python seda.py --demo rtl
.venv\Scripts\python seda.py --demo tts
.venv\Scripts\python seda.py --demo dictation
.venv\Scripts\python seda.py --hotkey ctrl+shift+f9
.venv\Scripts\python seda.py --no-tts
```

`--demo` and `--selftest` do not touch the hotkey, so they are safe while the
real app is running.

### Running beside the original Seda

The original app already owns `` ` ``. To try Seda Agent without stopping it:

```powershell
.venv\Scripts\python seda.py --hotkey ctrl+shift+f9 --mutex Local\SedaAgentTest
```

When you are ready to switch, quit the old app, remove its Startup shortcut,
and create a shortcut to this folder's `.venv\Scripts\pythonw.exe` with the
argument `seda.py` (working directory: this folder) in
`%APPDATA%\Microsoft\Windows\Start Menu\Programs\Startup`.

## Troubleshooting

- **Hotkey does nothing** — another app may own it (the original Seda owns
  `` ` `` while running). Stop that instance or pass `--hotkey`.
- **No answer sound** — check `tts.enabled` and the Windows volume; run
  `--selftest`. Persian needs a Persian voice.
- **"No brain" card** — free-form requests need `brain.provider` plus a key or
  a local Ollama server. Local commands still work.
- **Brain errors** — run `--check-brain`; the card shows the HTTP error, and
  `seda-agent.log` next to the app keeps the details.
- **Confirmation is stuck** — it auto-cancels after `ui.confirm_timeout`, and
  the stop button cancels immediately.
- **Remote desktop / automation** — the global hotkey needs a physical key
  event; synthetic key injection may be ignored by Windows.

The app writes a small rolling log to `seda-agent.log` beside `seda.py`. It is
git-ignored.

## Project layout

```
seda.py              hotkey, tinyasr audio pipeline, routing, app lifecycle
ui.py                glass pill and agent card renderer (Pillow + Win32)
agent.py             wake-word routing, local intents, model tool loop
intent.py            wake words and the offline command parser
skills.py            local tools, confirmations, file sandbox
llm.py               OpenAI-compatible chat/tool client
tts.py               Windows SAPI speaker
config.py            defaults and config.json merging
preview_agent.py     development preview renderer
fonts/               Inter and Vazirmatn (OFL)
models/              tinyasr en-fa model and Silero VAD
tinyasr.dll          tinyasr engine for Windows
```

## License

Seda Agent is distributed under the **GNU General Public License v3.0** because
it bundles and links against the GPL-licensed tinyasr engine. See `LICENSE` and
`THIRD_PARTY_NOTICES.md` for details.
