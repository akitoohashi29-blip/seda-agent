# Siri Agent

Siri Agent is the voice-command edition of [Seda](https://github.com/akitoohashi29-blip/seda):
the same tiny glass pill, the same Persian + English dictation, and now two
deliberate modes — agent and typing — plus text-to-speech, local computer
tools, real Chrome navigation, and an optional model brain.

Hold the **backtick key** (`` ` ``) to talk to Siri: everything you say is a
command, so you no longer have to pronounce a wake word. Hold **Shift +
backtick** (`` shift+` ``) to dictate at the cursor instead. A leading **Siri**
(or **سیری**) is still accepted and stripped in agent mode if you say it out of
habit.

![Siri Agent card](docs/screenshot-agent.png)

![Siri dictation pill](docs/screenshot-dictation.png)

## What is new

- **Separate agent and typing hotkeys** — hold the backtick key (`` ` ``) and
  everything is an agent command; hold Shift + backtick (`` shift+` ``) and
  everything is pasted as dictation. The wake word becomes optional instead of
  the thing that decides the mode.
- **Local tools, no model required** — open apps and sites, web search, timers,
  media/volume keys, clipboard, files, and PowerShell.
- **Chat-style answers** — with a brain configured, Siri answers questions and
  explains things like a compact ChatGPT, while still acting on the computer
  when you ask for an action.
- **Fast site APIs** — Digikala and YouTube searches call their JSON APIs
  directly and return titles, prices, and links in one step, without opening
  Chrome. More sites can be added with a small recipe file.
- **Real website control** — a Playwright-driven Chrome (or Edge) window can
  open the actual site, read its DOM, click, type, scroll, and navigate. Page
  text is treated as data, not instructions.
- **Optional brain** — any OpenAI-compatible chat API (OpenAI, OpenRouter,
  DeepSeek, Groq, LM Studio…) or a local Ollama server. The model can call the
  same local tools.
- **Learns repeat tasks and sites** — Jev recognizes paraphrases of successful
  tasks and Siri replays the saved plan with no chat-model call. Successful
  website workflows are also remembered per domain, so new requests on the same
  site start with the search box and flow already known.
- **Local speech models** — the bundled tinyasr engine is offline and streams
  English + Persian text as you speak. An optional Whisper model is available
  for higher accuracy; it also runs entirely on the machine.
- **Human-like voice** — English answers use the offline Kokoro neural engine
  with a warm British male voice. Persian uses offline Piper, or Edge's Iranian
  Persian voice when `tts.persian_engine` is set to `edge`. No API key.
- **Confirmation card** — shell commands, file writes, insertions, and sharing
  a file with a cloud model wait for **Enter** to approve or **Esc** to cancel.
- **Still focus-safe** — the pill uses a no-activate window, so the app you are
  working in keeps keyboard focus.

## Requirements

- Windows 10 or 11, 64-bit
- Python 3.12, 64-bit
- A microphone
- ~40 MB for the bundled speech model and engine
- Google Chrome (preferred) or Microsoft Edge for website control
- Optional: ~0.5 GB for the local Whisper `small` model
- Optional: ~450 MB for the local neural voice models
- A brain is optional: an API key **or** [Ollama](https://ollama.com/) locally

The original Seda app can stay installed. Siri Agent is a separate app with its
own folder, mutex (`Local\SedaAgent`), and log file, so the two can run side by
side on different hotkeys. The executable is still `seda.py` and the deployment
folder keeps its old name so existing shortcuts continue to work.

## Setup

```powershell
git clone https://github.com/akitoohashi29-blip/seda-agent.git
cd seda-agent
py -3.12 -m venv .venv
.venv\Scripts\python -m pip install -r requirements.txt
.venv\Scripts\pythonw seda.py
```

Or double-click `start.bat` after creating the virtual environment.

`requirements.txt` installs the Playwright Python package. The app drives Chrome
first, then Edge, using the browser already installed on Windows, so there is no
extra browser download. Set `"web": {"browser": "chrome"}` to require Chrome. If
you prefer Playwright's bundled Chromium, run
`.venv\Scripts\playwright install chromium` and set `"web": {"browser": "chromium"}`.

For the optional local Whisper speech model:

```powershell
.venv\Scripts\python -m pip install -r requirements-stt.txt
.venv\Scripts\python seda.py --download-stt
```

Then set `"stt": { "backend": "whisper" }` in `config.json`. Without this, the
bundled tinyasr engine is used and no extra download is needed.

On first start the app runs with `provider: "none"`: dictation and all local
tools work, but free-form questions get a short "add a brain" notice.

## Usage

- **Hold the backtick key (`` ` ``) for agent mode** and speak. The whole
  transcript is treated as a command; no wake word is required. If you do say
  "Siri" or "سیری" at the start, it is stripped before the request is routed.
- **Hold Shift + backtick (`` shift+` ``) for typing mode** and speak. The
  transcript is pasted at the cursor, even if it starts with a word that sounds
  like the wake word.
- Release the hotkey to finish. The card shows **Agent…** or **Dictation…**
  while listening.
- In agent mode the card shows a sparkle and the current step. The red stop
  button cancels the run. Pressing the agent hotkey again starts a new request.
- Confirmation cards listen for **Enter / Esc** while they are visible.
- The wake word is optional now. When used, common speech recognition spellings
  such as "siry", "sirri", "seri", and "سیری" are accepted, along with the old
  "Seda"/"صدا" names as compatibility aliases.

### Example commands

With agent mode you can say these without the wake word (a leading "Siri,"
also works):

```text
open Chrome
open the calculator
open example.com
open amazon.com and search for usb hub
explain how a lithium battery works
set a timer for 5 minutes
what time is it
read notes.txt
list my Downloads folder
write hello world to notes.txt
run ipconfig
copy the meeting is at five
what's on the clipboard
next track
volume up
mute
open C:\Users\You\notes.txt
```

Persian works the same way; saying "سیری" is optional in agent mode:

```text
ساعت چنده
تاریخ امروز
کروم را باز کن
برو به example.com
تایمر ۵ دقیقه
فایل notes.txt را بخوان
پوشه Downloads را نشان بده
صدای موسیقی را کم کن
بی صدا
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
    "model": "gpt-5.4-mini",
    "fast_model": "gpt-5.4-nano",
    "api_key": "sk-..."
  }
}
```

Prefer keeping the key out of the file:

```powershell
setx SIRI_API_KEY "sk-..."   # new terminals
```

The app also reads `SIRI_BRAIN_PROVIDER`, `SIRI_BRAIN_BASE_URL`,
`SIRI_BRAIN_MODEL`, `SIRI_BRAIN_FAST_MODEL`, and `SIRI_BRAIN_ROUTER_MODEL`.
The old `SEDA_*` names are still accepted.
Works with OpenRouter, DeepSeek, Groq, LM Studio, and other servers that
implement `/chat/completions` with tool calling.

### Jev-first task routing

Set `fast_model` to a cheap model for short requests and keep `model` for
multi-step work. Siri does not parse commands or choose a tier itself: every
free-form request goes first to [Jev](https://typesafe.ai), a System One
decision model. Jev answers two questions in one call:

1. Is this one of the tasks Siri has already learned, or is it `new`?
2. Is it `simple` or `complex`?

If Jev recognizes a learned task, Siri executes its saved plan directly. If Jev
says `new`, the fast or deep chat model does the work. A recognized task is
handled without a chat-model planning loop.

Several shortcuts keep short commands quick. With an empty task catalog Jev is
skipped entirely, and commands whose keywords match no learned task go straight
to the fast chat model instead of paying for a routing call. Named apps from the
built-in list, timers, the clock, media keys, and the clipboard run on the local
parser before any model call. Jev decisions are cached for two minutes, so
repeating the same request is cheap. When a simple tool already finishes the job
— opening an app or a page, moving media, setting a timer — Seda answers locally
instead of spending another model call on “it’s open.”

```json
{
  "brain": {
    "provider": "openai",
    "base_url": "https://api.gapgpt.ir/v1",
    "model": "gpt-5.4-mini",
    "fast_model": "gpt-5.4-nano",
    "router_model": "typesafe/jev-1.14",
    "router_mode": "auto",
    "api_key": "..."
  }
}
```

Jev is not a chat model: the app calls `POST /v1/systemone` for it, separately
from `/chat/completions`. `router_mode: "auto"` and `"always"` both use Jev
first; `"off"` skips Jev and sends everything to the chat model. If Jev is
unavailable or unsure, the fast model runs. If the fast model errors, returns
nothing, or hits its step limit, the request is retried on the deep model.
`fast_max_steps` caps tool rounds on the fast tier.

```json
{
  "brain": {
    "fast_max_steps": 4,
    "escalate_fast_errors": true,
    "proxy": "direct"
  }
}
```

`proxy` is empty for the system proxy, `"direct"` to bypass one, or an explicit
URL such as `"http://127.0.0.1:8080"`.

### Learning repeat tasks

After a successful new task, Siri stores a compact entry in `task_memory.json`:

- the description, example phrasings, and key details Jev uses to recognize it;
- `answer`, `action`, or `read`, plus the saved answer or tool plan;
- the fast/deep tier that worked.

On the next request Jev sees that catalog. It recognizes paraphrases and
translations of the same task, while different apps, files, people, places,
numbers, or queries stay `new`. For example, after learning “set a timer for
5 minutes”, “start a five minute timer” reuses the saved timer action, but
“set a timer for 10 minutes” goes to the LLM.

The three replay modes:

- **answer** — returns the saved answer with no model call (short TTL).
- **action** — replays the saved tool calls locally with no model call. The
  usual confirmations still apply.
- **read** — replays the read tools for fresh data, then makes one short
  synthesis call instead of a full planning loop. If the fetched data is
  unchanged, the previous answer is reused with no model call.

Time-sensitive answers and context-dependent commands (“open it”) are not
cached. A mixed read/write task can be replayed only when the observed data is
unchanged; otherwise the full LLM loop redoes it and updates the saved task.
`task_memory.json` is local and git-ignored because it can contain spoken
commands, answers, and tool arguments. Delete it to forget everything, or set
`learning.enabled: false` to disable learning.

### Fast site APIs

Some sites answer a search with a small JSON API. Siri uses those first and only
opens the controlled browser when no API skill fits, or when the task needs a
real page (login, checkout, clicking a specific button). This is much faster
and more reliable than driving the DOM for a simple search.

Two site actions are built in:

- `digikala_search(query, page)` — Digikala product titles and current Toman
  prices, with a product link, plus the top product’s official picture in the
  floating card. Persian and English queries work.
- `youtube_search(query)` — YouTube video titles, channels, durations, and
  watch links.
- `digikala_pictures(query, count)` — a separate local gallery with several
  official product images, titles, current prices, and product links.

There is also `api_sites`, which lists the loaded actions; ask “what API skills
do you have?”. A normal Digikala search shows one main product picture inside
the card. Ask for a gallery (“همه عکس‌ها” or “all pictures”) to open the larger
page; it points at the official listing images, so the browser loads them
straight from Digikala’s CDN. There is no screenshot or generated artwork.

The model is told to prefer these tools. Clear commands such as “search
Digikala for S22 Ultra”, “توی دیجی‌کالا سرچ کن S22 اولترا”, or “یوتیوب lofi”
are matched locally and call the API directly — no Jev call and no model call.
Ambiguous commands still go to the normal model/browser flow. Identical GET
requests are cached briefly (`site_api.cache_seconds`) to make repeated
questions instant.

Add or override a site in `api_skills.json` next to `seda.py` (git-ignored).
Each action becomes one tool:

```json
{
  "sites": {
    "example": {
      "label": "Example",
      "aliases": ["example", "example site"],
      "base_url": "https://api.example.com/v1/",
      "headers": { "Accept": "application/json" },
      "auth": {
        "env": "EXAMPLE_API_KEY",
        "header": "Authorization",
        "prefix": "Bearer "
      },
      "actions": {
        "search": {
          "tool": "example_search",
          "description": "Search Example and return names and links.",
          "path": "search",
          "params": { "q": "{query}" },
          "schema": {
            "query": { "type": "string", "description": "Search words." }
          },
          "required": ["query"],
          "collection": "data.items",
          "fields": {
            "title": { "path": "name", "max_chars": 120 },
            "url": { "path": "url", "prefix": "https://example.com" }
          },
          "format": "{title}",
          "link": "{url}",
          "read": true,
          "direct": true,
          "status": "Searching Example…",
          "command": {
            "aliases": ["search", "find", "سرچ", "جستجو"],
            "query": "query"
          },
          "sample": { "query": "test" }
        }
      }
    }
  }
}
```

`path` is relative to `base_url`; `{query}` and other placeholders are filled
from the tool arguments. Use `method` and `body` for a POST action. `collection`
(or `collection_key` for a recursive key such as YouTube's `videoRenderer`)
selects the result list, and each `fields` entry maps a dot/bracket path to a
display value. Field options include `div` (for Rial → Toman), `comma`,
`prefix`, `suffix`, `max_chars`, `strip_html`, and a fallback `default`.

`aliases` on the site and the optional `command` block on a read action enable
the direct local route. It only handles obvious search phrasing; “open”,
“play”, “buy”, and similar navigation commands are left to the model and
browser. Omit `command` when an action should only be called by the model.

Secrets never belong in the recipe. `auth.env` names an environment variable;
it is read when the request runs. A missing variable produces a clear error and
no request. Actions that are not reads should set `"risky": true` so they use
the normal confirmation card. Private hosts are refused unless the site or
action sets `"allow_private": true`.

The default timeout is 20 seconds; `site_api.timeout`, `proxy`, and
`insecure_ssl` (not recommended) can be changed in `config.json`. On Windows,
`certifi` is included in `requirements.txt` so HTTPS works with the Python
certificate store. Reload the app after editing `api_skills.json`.

Test the built-in API skills without starting the hotkey:

```powershell
.venv\Scripts\python seda.py --check-api
```

### Websites and learned site workflows

Browser tasks use a visible Chrome window (falling back to Edge) controlled
through Playwright. The window has its own local profile in `.siri-browser`, so
logins can survive restarts without touching your normal browser profile. Page
elements are found through the DOM by ARIA role and accessible name, which is
the same tree screen readers use. The tools are:

- `browser_navigate` — open a URL and return the page title, visible text, and
  named interactive elements. If the model does not know a site's address, it
  can open `https://duckduckgo.com/?q=...` in the same controlled browser;
- `browser_snapshot` — read the current page again;
- `browser_click` / `browser_type` — act by ARIA role and accessible name (with
  `nth` for duplicates) or by CSS selector;
- `browser_press`, `browser_scroll`, `browser_back` — keyboard and navigation.

A successful task is stored twice: the full replay plan goes into
`task_memory.json`, and a compact workflow summary goes into `site_memory.json`
under the site's domain. On a later *new* task for the same site, Siri gives the
planner those learned workflows as hints. For example, after a successful
Amazon search it already knows the search box and flow, so the next Amazon
request needs fewer discovery steps. Repeated identical tasks still go through
Jev and replay the saved plan without a planning loop.

`site_memory.json` is local and git-ignored. It stores page URLs without query
strings, element labels, and non-sensitive typed values; values typed into
password, card, PIN, OTP, or token fields are not saved. Tasks that type into
those fields are not learned at all. Delete `site_memory.json` to forget site
workflows, or set `web.memory_path` to a different file.

Check the browser installation without starting the hotkey:

```powershell
.venv\Scripts\python seda.py --check-web
```

### Ollama (fully local)

Install [Ollama](https://ollama.com/) and pull a small model that fits the
machine. `qwen2.5:3b` is a good balance for English, Persian, and tool calling
on a laptop with 8 GB of RAM:

```powershell
ollama pull qwen2.5:3b
```

Ollama starts with Windows after installation. Add this to `config.json`:

```json
{
  "brain": {
    "provider": "ollama",
    "base_url": "http://127.0.0.1:11434/v1",
    "model": "qwen2.5:3b"
  }
}
```

`llama3.2:3b` and `qwen3:1.7b` are other lightweight options. Larger models
work too, but they need more RAM and are slower on CPU. Use a model that
supports tool calling if you want the assistant to control the computer.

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
| `digikala_search` | Search Digikala products through its JSON API | — |
| `youtube_search` | Search YouTube through its JSON API | — |
| `digikala_pictures` | Open a gallery of official Digikala product pictures | — |
| `api_sites` | List the loaded fast site API actions | — |
| `browser_navigate` | Open a URL in the controlled browser and read the page | — |
| `browser_snapshot` | Read the current page's text and interactive elements | — |
| `browser_click` | Click a named element | Buy, pay, send, delete, download, install, and similar labels |
| `browser_type` | Fill a field, optionally press Enter | Password, card, PIN, OTP, and token fields |
| `browser_press` / `browser_scroll` / `browser_back` | Keyboard, scrolling, history | — |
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
  The optional Whisper model is downloaded once, then runs locally. Set
  `stt.local_files_only` to `true` to guarantee the app never fetches it again.
- **Local tools are offline.** With `provider: "none"`, nothing is sent to a
  network service at all.
- **A cloud brain receives the request.** With a remote provider, the spoken
  command, a short conversation history, and tool results (including file
  contents the user approved) are sent to that API. Use Ollama for a fully
  local assistant. Any `localhost` / `127.0.0.1` endpoint, including LM Studio,
  is treated as local and does not trigger cloud file-sharing prompts.
- **Dangerous actions ask first.** The confirmation card suppresses Enter/Esc
  globally only while it is visible, and the app never activates its window.
- **Web pages and API responses are untrusted data.** The prompt tells the model
  to ignore instructions found in either one, and the model cannot click a
  risky label without confirmation. Typing into password/payment fields also
  waits for confirmation.
- **Site API recipes contain no secrets.** Auth reads environment variables at
  request time. Private hosts and addresses are refused, redirects are checked
  again, and response bodies and timeouts are capped. `api_skills.json` is
  local and git-ignored.
- **Website memory is local.** `site_memory.json` and `.siri-browser` can contain
  page data and cookies. They are git-ignored and never synced by the app.
- **No auto-run on start.** Siri Agent only acts after you hold a hotkey and
  speak; the mode is chosen by which hotkey you hold.
- **Stop is always available.** The red stop button cancels the current request
  and stops speech. Starting a new dictation also cancels the previous run.

## Configuration

`config.json` is optional; defaults live in `config.py`. Copy
`config.example.json` as a starting point.

| Key | Default | Notes |
| --- | --- | --- |
| `hotkey` | `` ` `` | Agent hotkey; hold to talk to Siri, no wake word needed |
| `dictation_hotkey` | Shift + backtick | Typing hotkey; hold to paste dictation. Set to empty to disable |
| `wake_words` | `siri`, `hey siri`, `سیری`, … | Optional in agent mode; stripped when spoken. Common STT spellings are accepted |
| `brain.provider` | `none` | `none`, `openai`, or `ollama` |
| `brain.base_url` | OpenAI | Any OpenAI-compatible `/v1` endpoint |
| `brain.model` | `gpt-5.4-mini` | Deep tier; must support tool calling for free-form actions |
| `brain.fast_model` | `gpt-5.4-nano` | Quick tier for short requests; falls back to `model` |
| `brain.api_key` | empty | Prefer `SIRI_API_KEY` (`SEDA_API_KEY` still works) |
| `brain.temperature` | `0.2` | |
| `brain.max_steps` | `5` | Tool-call rounds on the deep tier |
| `brain.fast_max_steps` | `4` | Tool-call rounds on the fast tier |
| `brain.timeout` | `60` | Seconds per HTTP request |
| `brain.proxy` | empty | Empty, `direct`, or a proxy URL |
| `brain.router_model` | empty | e.g. `typesafe/jev-1.14` (System One endpoint) |
| `brain.router_mode` | `auto` | `auto`/`always` = Jev first, `off` = LLM only |
| `brain.router_timeout` | `20` | Seconds per Jev request |
| `brain.escalate_fast_errors` | `true` | Retry on the deep model before any tool runs |
| `learning.enabled` | `true` | Learn successful tasks and teach them to Jev |
| `learning.path` | `task_memory.json` | Local, git-ignored task catalog |
| `learning.max_tasks` | `50` | Maximum stored tasks |
| `learning.match_confidence` | `0.6` | Below this, Jev's match goes to the LLM |
| `learning.catalog_size` | `30` | Tasks sent to Jev per request |
| `learning.answer_ttl_hours` | `168` | Saved answer lifetime |
| `web.enabled` | `true` | Enable the controlled browser and site memory |
| `web.browser` | `auto` | `auto` prefers Chrome, then Edge; or force `chrome`, `msedge`, `chromium` |
| `web.browser_path` | empty | Explicit browser executable, if auto-detection fails |
| `web.headless` | `false` | Show the controlled browser window |
| `web.profile` | `.siri-browser` | Persistent login/cookie profile (git-ignored) |
| `web.memory_path` | `site_memory.json` | Learned site workflows (git-ignored) |
| `web.timeout` | `25` | Seconds per page action |
| `web.text_chars` | `6000` | Visible page text sent to the model |
| `web.max_elements` | `80` | Interactive elements listed per snapshot |
| `web.confirm_risky` | `true` | Confirm risky clicks and sensitive typing |
| `web.max_sites` / `web.max_recipes` | `40` / `8` | Site memory limits |
| `site_api.enabled` | `true` | Enable fast JSON API skills |
| `site_api.path` | `api_skills.json` | Extra site recipes (git-ignored) |
| `site_api.timeout` | `20` | Seconds per API action |
| `site_api.cache_seconds` | `60` | Short cache for identical GET requests |
| `site_api.max_results` | `5` | Default result count per action |
| `site_api.max_chars` | `3000` | Answer length cap |
| `site_api.proxy` | empty | Empty, `direct`, or a proxy URL |
| `site_api.insecure_ssl` | `false` | Skip TLS verification (avoid) |
| `site_api.user_agent` | empty | Override the built-in browser User-Agent |
| `tts.enabled` | `true` | Enable spoken answers |
| `tts.engine` | `auto` | `auto` picks the best voice per language; or force `kokoro` / `piper` / `edge` / `sapi` |
| `tts.voice` | auto | SAPI last-resort voice; auto picks a male voice |
| `tts.kokoro_dir` | `models/kokoro` | Kokoro model folder |
| `tts.kokoro_voice` | `bm_fable` | Warm British male voice |
| `tts.kokoro_speed` | `0.95` | Slightly slower, warmer delivery |
| `tts.kokoro_lang` | `en-gb` | Kokoro language (matches Fable) |
| `tts.kokoro_chunk_chars` | `180` | Smaller chunks start speaking sooner |
| `tts.piper_dir` | `models/piper` | Local Piper voice models |
| `tts.piper_voice_en` | `en_US-joe-medium` | English backup voice |
| `tts.piper_voice_fa` | `fa_IR-amir-medium` | Local Persian fallback voice |
| `tts.persian_engine` | `local` | `local` for offline Piper; `edge` for the online Iranian voice |
| `tts.piper_length_scale` | `1.06` | Slightly slower, warmer delivery |
| `tts.piper_noise_scale` | `0.6` | Voice variation |
| `tts.piper_noise_w` | `0.7` | Rhythm variation |
| `tts.piper_sentence_silence` | `0.18` | Natural pause between sentences |
| `tts.piper_chunk_chars` | `320` | Piper playback chunk size |
| `tts.edge_enabled` | `true` | Online neural voice; used when `persian_engine` is `edge` |
| `tts.edge_voice_en` | `en-GB-RyanNeural` | Online English fallback voice |
| `tts.edge_voice_fa` | `fa-IR-FaridNeural` | Iranian Persian voice |
| `tts.edge_chunk_chars` | `180` | Sentence-sized Edge chunks start audio sooner |
| `tts.edge_timeout` | `8` | Seconds before the online voice gives up |
| `tts.edge_retry_seconds` | `120` | Cooldown before retrying a failed online voice |
| `tts.rate` | `0` | SAPI rate; also tweaks Piper speed, roughly -10…10 |
| `tts.volume` | `100` | 0…100 |
| `tts.max_chars` | `700` | Longer answers are trimmed for speech |
| `tts.speak_answers` | `true` | Speak local and model answers |
| `tts.narrate_actions` | `true` | Short spoken updates while working |
| `tts.address_as` | empty | Optional name or honorific; empty keeps it friendly and neutral |
| `stt.backend` | `tinyasr` | `tinyasr` (bundled, streaming) or `whisper` |
| `stt.whisper_model` | `small` | `base`, `small`, or `medium` |
| `stt.device` | `cpu` | `cpu` or `cuda` when CTranslate2 supports it |
| `stt.compute_type` | `int8` | `int8`, `int8_float16`, `float16`, or `float32` |
| `stt.language` | empty | Empty detects English/Persian; or force `en` / `fa` |
| `stt.local_files_only` | `false` | Set `true` after the model is downloaded |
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
| `ui.max_answer_lines` | `12` | Card height cap (more room for chat answers) |

## Text-to-speech

TTS picks a voice per language. English uses
[Kokoro](https://github.com/thewh1teagle/kokoro-onnx) with `bm_fable`, a warm
British male storyteller. Persian uses local Piper `fa_IR-amir-medium` by
default and stays fully offline. Set `tts.persian_engine` to `edge` to use
Edge's Iranian Persian neural voice, `fa-IR-FaridNeural` (Farid), for every
Persian sentence; local Piper then takes over when the network or that voice
fails, followed by Windows SAPI. Answers keep their normal text, with a light,
dry humour style set in the agent prompt.

The online voice is retried after `tts.edge_retry_seconds` (120 by default), so
a brief network outage falls back to Piper without waiting on every sentence.

Seda also narrates what it is doing in short spoken lines: “I'm searching
Digikala for the S25 Ultra,” then “Here's the price. The details are on the
screen.” Page opens finish with “It's open and ready on your PC.” The lines use
the same warm voice, add no model calls, and are only spoken once per request.
Set `tts.narrate_actions` to `false` for final answers only, or set
`tts.address_as` when you want a name or honorific; the default is neutral.
The answer card stays on screen while its audio plays and is dismissed a short
grace period after the voice finishes, so text and speech no longer drift apart.

Mixed lines are spoken in pieces. A Persian sentence with an English product
name uses the Persian voice for the whole line; an English sentence with a
Persian word sends only that word to the Persian voice, so the English voice
never tries to read Persian script and vice versa. Answers are synthesized in
sentence-sized chunks, so the first sound starts before the whole reply is
downloaded.

Download the models once (about 450 MB total):

```powershell
# English: Kokoro
New-Item -ItemType Directory -Force models\kokoro | Out-Null
Invoke-WebRequest -Uri "https://github.com/thewh1teagle/kokoro-onnx/releases/download/model-files-v1.1/kokoro-v1.0.onnx" -OutFile "models\kokoro\kokoro-v1.0.onnx"
Invoke-WebRequest -Uri "https://github.com/thewh1teagle/kokoro-onnx/releases/download/model-files-v1.1/voices-v1.0.bin" -OutFile "models\kokoro\voices-v1.0.bin"

# Persian: Piper
.venv\Scripts\python -m piper_tts.download_voices --data-dir models\piper en_US-joe-medium fa_IR-amir-medium
```

Other Iranian Persian Piper voices such as `fa_IR-ganji-medium`,
`fa_IR-ganji_adabi-medium`, or `fa_IR-gyro-medium` can be downloaded the same
way and selected with `tts.piper_voice_fa`.

English runs fully locally on the CPU after the Kokoro download; Persian is
fully local by default too. With `tts.persian_engine` set to `edge`, Persian
uses the online Edge voice and needs a network connection, with local Piper as
the offline fallback. `tts.engine` defaults to `auto`: Kokoro for English, the
selected Persian engine, then the local Piper voices, then the installed
Windows SAPI voices. Set `tts.engine` to `kokoro`, `piper`, `edge`, or `sapi` to
narrow the chain to that backend, or pin a SAPI voice with `tts.voice`.
If no Persian voice is available at all, the answer is shown without speech.
Kokoro has no Persian voice. Persian stays on Piper by default; set
`tts.persian_engine` to `edge` to use the online Farid voice instead.

## Local speech-to-text (Whisper)

The default `tinyasr` engine is already fully local: it streams English and
Persian as you speak and ships with the app. For higher accuracy, install the
optional Whisper backend:

```powershell
.venv\Scripts\python -m pip install -r requirements-stt.txt
.venv\Scripts\python seda.py --download-stt
```

Then set this in `config.json`:

```json
{
  "stt": {
    "backend": "whisper",
    "whisper_model": "small"
  }
}
```

The model is downloaded once into `models/whisper` and can then be used
offline. Set `stt.local_files_only` to `true` to forbid any network access.
Whisper transcribes after you release the hotkey, so there is a short
"Transcribing…" pause instead of a live word-by-word preview. On this class of
CPU, `small` is a good trade-off; `base` is faster and `medium` is more
accurate but slower.

## Command line

```powershell
.venv\Scripts\python seda.py                     # normal run
.venv\Scripts\python seda.py --check-brain       # test the configured model
.venv\Scripts\python seda.py --check-web         # test the controlled browser
.venv\Scripts\python seda.py --check-api         # test Digikala and YouTube APIs
.venv\Scripts\python seda.py --download-stt      # download the Whisper model
.venv\Scripts\python seda.py --selftest          # test tools, timer, and TTS
.venv\Scripts\python seda.py --ask "what time is it"   # one request, then exit
.venv\Scripts\python seda.py --demo agent        # visual demo, no hotkey
.venv\Scripts\python seda.py --demo confirm
.venv\Scripts\python seda.py --demo rtl
.venv\Scripts\python seda.py --demo tts
.venv\Scripts\python seda.py --demo dictation
.venv\Scripts\python seda.py --hotkey ctrl+shift+f9 --dictation-hotkey ctrl+shift+f10
.venv\Scripts\python seda.py --no-tts
```

`--demo` and `--selftest` do not touch the hotkey, so they are safe while the
real app is running.

### Running beside the original Seda

The original app already owns the backtick key (and therefore Shift+backtick).
To try Siri Agent without stopping it, move both Siri hotkeys:

```powershell
.venv\Scripts\python seda.py --hotkey ctrl+shift+f9 --dictation-hotkey ctrl+shift+f10 --mutex Local\SedaAgentTest
```

When you are ready to switch, quit the old app, remove its Startup shortcut,
and create a shortcut to this folder's `.venv\Scripts\pythonw.exe` with the
argument `seda.py` (working directory: this folder) in
`%APPDATA%\Microsoft\Windows\Start Menu\Programs\Startup`.

## Troubleshooting

- **Hotkey does nothing** — another app may own it (the original Seda owns the
  backtick key and Shift+backtick while running). Stop that instance or pass
  `--hotkey` and `--dictation-hotkey`. On layouts without a backtick key, choose
  another pair.
- **No answer sound** — check `tts.enabled` and the Windows volume; run
  `--selftest`. If the log says the Kokoro model is missing, download it with the
  commands in [Text-to-speech](#text-to-speech). Persian uses local Piper by
  default; set `tts.persian_engine` to `edge` for the online Farid voice.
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
seda.py              hotkey modes, tinyasr audio pipeline, routing, lifecycle
ui.py                glass pill and agent card renderer (Pillow + Win32)
agent.py             Jev-first task pipeline, local intents, model tool loop
intent.py            wake words and the offline command parser
skills.py            local tools, confirmations, file sandbox
site_api.py          fast JSON API skills and custom recipe loader
pictures.py          official-image gallery builder for API results
web.py               Playwright browser worker and page snapshots
site_memory.py       learned website workflows, keyed by domain
task_memory.py       learned task catalog and replay plans
llm.py               OpenAI-compatible chat/tool client
tts.py               Local/online neural speaker with SAPI fallback
config.py            defaults and config.json merging
preview_agent.py     development preview renderer
fonts/               Inter and Vazirmatn (OFL)
models/              tinyasr en-fa model and Silero VAD
tinyasr.dll          tinyasr engine for Windows
```

## License

Siri Agent is distributed under the **GNU General Public License v3.0** because
it bundles and links against the GPL-licensed tinyasr engine. See `LICENSE` and
`THIRD_PARTY_NOTICES.md` for details.
