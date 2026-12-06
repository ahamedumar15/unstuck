# Unstuck

**An AI IT teammate that lives on your Windows laptop.**

Describe a laptop problem in English, Sinhala or Tamil. Unstuck collects real local
performance data, explains the likely contributing factors (separating observed evidence
from assumptions), proposes one safe fix, and runs it only after you approve. It then
measures whether things improved. If they didn't, it drafts an evidence-backed IT ticket.

Everything runs locally. AI is optional: a free Gemini key or a local Ollama/Gemma model
can be added, and a rule-based engine always works offline.

> **Status: Phase 8 (Gemini investigation agent).** With a Gemini key, Unstuck can look into a problem
> before answering: Gemini calls read-only checks on your laptop (health, CPU and memory history, busiest
> apps, disks, network, startup apps, recent Windows updates, uptime, Unstuck's own rules), may ask you one
> short question, and explains what it found, with the steps it took shown in the chat. Unstuck's rules
> check every fix and every number it proposes, severity and confidence still come from the rules, and
> nothing runs without **APPROVE FIX**. It is bounded (8 tool calls, 6 model calls and 45 s per message, 3
> questions per conversation, 300 000 tokens per day by default) and falls back to the offline rules.
> Turn it off or change the budget under Settings → Google Gemini. See docs/DIAGNOSIS.md.
>
> **Phase 7 (IT handoff and productivity).** When Unstuck can't solve a problem it offers an
> evidence-backed IT ticket built from the recorded session (evidence, approvals, results,
> verification), optionally summarised by Gemini without changing any fact, and exportable as
> Markdown or JSON. Tickets are local drafts and are never submitted anywhere. A Productivity page
> reports metrics computed only from recorded events, with time saved estimated only against
> manually measured baselines.
>
> **Phase 6 (multilingual voice).** Type, or talk in **Voice mode**, in English, Sinhala or Tamil:
> a hands-free conversation on Gemini Live with an animated orb, in the language chosen in the chat
> menu (opt-in under Settings, it streams your voice to Google while open). Unstuck answers out loud
> with a short summary and the fix card stays in the chat. Replies to typed messages can be read aloud
> with installed Windows voices ("Speak replies"; there is no Sinhala voice, so those stay text).
> See docs/VOICE.md.
>
> **Phase 5 (verification engine).** Diagnoses end in a dry-run card; **APPROVE FIX**
> runs only that action from a fixed allow-list (close an app gracefully, end a leaking process,
> clean old temp files, empty the Recycle Bin, flush DNS) with your normal user rights, fully
> audited. Unstuck then measures the laptop for ~30 s and compares it with measurements taken
> immediately before the fix: **Improved**, **Unresolved** or **Inconclusive**, with the before,
> after and difference shown. A fix that ran successfully is never reported as "fixed" on its own.
> A productivity timer measures the time from your first message to the verified result and
> compares it only with a baseline you measured yourself.

## Requirements

- Windows 10 or 11
- Python 3.11 or newer (developed on 3.14)
- No paid services

## Setup

From the project root in PowerShell:

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install --upgrade pip
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
Copy-Item .env.example .env      # optional; edit to add keys
```

Or run everything in one step: `powershell -ExecutionPolicy Bypass -File scripts\setup.ps1`

## Run

```powershell
.\.venv\Scripts\python.exe run.py            # desktop app
.\.venv\Scripts\python.exe run.py --background  # only the floating icon and tray, no dashboard
.\.venv\Scripts\python.exe run.py --check    # headless health check (exit 0 = healthy)
.\.venv\Scripts\python.exe -m pytest         # tests
```

## Configuration

All settings are environment variables. They can also go in `.env`, but real environment
variables take precedence. See [.env.example](.env.example).

| Variable | Default | Purpose |
| --- | --- | --- |
| `UNSTUCK_AI_PROVIDER` | `auto` | `auto`, `gemini`, `ollama` or `rules` |
| `GEMINI_API_KEY` | *(empty)* | Optional free-tier Gemini key |
| `GEMINI_MODEL` | `gemini-3.5-flash-lite` | Gemini model name (fast, and the most reliably available on the free tier in testing) |
| `GEMINI_FALLBACK_MODEL` | `gemini-3.8-flash` | Tried if the main model is unavailable or overloaded (empty disables) |
| `GEMINI_AGENT_MODEL` | *(empty)* | Model for the investigation agent (empty = `GEMINI_MODEL`) |
| `UNSTUCK_AGENT_ENABLED` | `true` | Let Gemini investigate with read-only tools (needs a Gemini key) |
| `UNSTUCK_AGENT_DAILY_TOKENS` | `300000` | Daily token budget for the agent (10 000–5 000 000); resets at local midnight |
| `UNSTUCK_BACKGROUND_AGENT` | `false` | Let the agent investigate red alerts in the background (opt-in; sends redacted measurements to Google) |
| `OLLAMA_ENABLED` | `false` | Use a local Ollama server |
| `OLLAMA_URL` | `http://localhost:11434` | Ollama endpoint |
| `OLLAMA_MODEL` | `gemma3:4b` | Local model name |
| `UNSTUCK_DATA_DIR` | `data/` | Database and logs location |
| `UNSTUCK_DB_PATH` | `<data>/unstuck.db` | SQLite file |
| `UNSTUCK_LOG_DIR` | `<data>/logs` | JSON-lines log files |
| `UNSTUCK_LOG_LEVEL` | `INFO` | Log verbosity |
| `UNSTUCK_LANGUAGE` | `en` | `en`, `si` or `ta` |
| `UNSTUCK_DEMO_MODE` | `false` | Demo mode |
| `UNSTUCK_OFFLINE_MODE` | `false` | Never contact any AI service |
| `UNSTUCK_SHARE_PROCESS_NAMES` | `false` | Allow process names to be sent to cloud AI |
| `UNSTUCK_NETWORK_CHECKS` | `true` | Periodic TCP connectivity checks |
| `UNSTUCK_NETWORK_TEST_HOST` | `www.msftconnecttest.com` | Connectivity test endpoint |
| `UNSTUCK_NETWORK_TEST_PORT` | `80` | Test endpoint port |
| `UNSTUCK_VERIFY_WINDOW_S` | `30` | Seconds to measure after a fix before the verdict (15–120) |
| `UNSTUCK_BASELINE_MINUTES` | *(not set)* | Your own measured time to resolve an issue without Unstuck (never guessed) |
| `UNSTUCK_BASELINE_INTERACTIONS` | *(not set)* | Optional: steps that took without Unstuck |
| `UNSTUCK_SPEAK_REPLIES` | `false` | Read replies to typed messages aloud when a Windows voice exists for the language |
| `GEMINI_VOICE_MODE_ENABLED` | `false` | Allow Voice mode (streams your voice to Google Gemini while it is open) |
| `GEMINI_VOICE_MODEL` | `gemini-3.8-live` | The Gemini Live model used by Voice mode |

Changes made on the Settings page are saved locally and override these values. The API
key can only be set in the environment or `.env`.

## Using the app

- **Floating icon and tray.** Unstuck keeps a small round "AI" icon on your desktop (drag it to any screen edge; it remembers where) and a tray icon. Click either to open the chat popup from any app. Right-click for Open chat, Open dashboard, Settings and **Quit Unstuck**. Closing the dashboard only hides it; the app keeps running until you quit from that menu. The health dot reacts at once, from a single reading: amber from 70% CPU, 80% memory or an 85% full drive, red from 90%, 92% or 95% (so a short spike can flash it). When CPU stays at 90% or more, memory at 92% or more used, or any drive 95% or more full **for 3 seconds**, the icon also **glows red** (pulsing gently until you open the chat, then steady until the problem clears) and Unstuck quietly prepares a diagnosis and a fix card in the background using its offline rules (it retries for up to about 45 seconds if the rules don't see the problem yet). **Click the icon and the chat opens as a fresh conversation with that card already there**, ready to Approve or Reject (nothing is fixed without your approval; the Gemini wording is added when you open it). If you turn on **Settings → Google Gemini → "Let the Gemini agent investigate red alerts in the background"** (off by default), the Gemini agent investigates the red problem on its own instead, without asking you anything, so the chat opens with its finished step list, its summary and its fix card; if it can't finish, the offline rules prepare the card as usual. **Settings → Desktop** sets floating icon + tray, tray only, or off (then closing the dashboard quits), turns the red glow and the prepared fix on or off, and optionally starts Unstuck with Windows. Run with `--background` to start with only the icon and tray. A second launch just opens the running copy's chat.
- **Navigate** the dashboard with the sidebar or `Ctrl+1` … `Ctrl+6`. Below 1100 px the sidebar collapses to icons. **Ask Unstuck** (top of the sidebar) opens the chat.
- **Diagnose my laptop** (Overview) opens the chat popup. Press Enter to send, Shift+Enter for a new line. Diagnosis takes a few seconds (it waits for at least 10 s of measurements). Hover over the confidence badge to see how it was computed.
- **Gemini agent.** With a Gemini key, the provider on Automatic or Gemini, and Offline mode off, a message
  that describes a problem starts an investigation: a short live list shows what Unstuck is checking
  ("Looked at the busiest apps", …), then you get a summary and the usual diagnosis card. It may ask you one
  short question first (answer it like any message, "yes" included); at most 3 per conversation. It
  never runs anything: a fix it suggests is a normal card and only **APPROVE FIX** runs it. If it can't finish
  (timeout, limit, Gemini error, budget used up) a one-line note names the reason and the offline rules'
  diagnosis is shown instead. **Settings → Google Gemini** has the **Gemini agent** switch, the **daily token
  budget** (default 300 000) and **Used today**.
- **Device Health** shows live charts, disks, network verdicts, processes (by CPU or memory) and memory-growth findings. Select a process and use **Close selected app…** to preview a graceful close.
- **Voice:** press the microphone in the chat popup's text box (or `Ctrl+M`) to open **Voice mode**, a hands-free
  conversation with an animated orb, on Gemini Live. Pick English, Sinhala or Tamil in the popup's ⋮ menu first.
  The first time it asks "Turn on Voice mode?" (it streams your voice, and the replies it reads out, to Google
  while open; the setting is under Settings → Voice). Unless you share process names, it says "the app shown on
  screen" instead of an app's name. Just talk: Unstuck answers out loud with a short summary, and the fix card and APPROVE FIX
  button appear in the chat as usual. "Fix it" shows the suggested fix again; only the APPROVE FIX button runs
  it. **Speak replies** also reads replies to typed messages (`pip install -r requirements-voice.txt`).
- **Instant fixes** (Overview): problems measured right now, each with its dry run on the card. **Approve fix** is
  the one click that runs it (then it's verified before/after). **Details** shows the full dry run; **Ask Unstuck
  about this** opens the assistant. When nothing is wrong, it says so.
- **IT tickets:** when a fix doesn't help (or there's no safe fix), press **Prepare IT ticket**:
  four short questions about how the problem looks to you appear (tap an answer, or skip them all). Review the
  ticket on **IT Tickets**, then Copy or export it into your helpdesk. Unstuck never sends it anywhere. For 14
  days it keeps watching for the same problem and notes on the ticket each time it comes back. When IT says it's
  fixed, press **IT says it's fixed – check now**: Unstuck measures again, and only closes the ticket as
  verified fixed if the problem is measurably gone.
- **Productivity** (`Ctrl+6`) shows measured metrics. Enter your team's survey baselines there; time saved
  is only estimated against them.
- **Verification** appears under every executed fix: a live timeline while it measures, then the
  before / after / difference table, the verdict and why. Set your manual baseline in **Settings →
  Verification & productivity** to compare the measured time with it.
- **Demo mode** switches to a simulation marked **DEMO DATA**. Start and stop scenarios on Device Health. Nothing is executed or saved.
- **Settings → Test Gemini / Test connection** check your Gemini key and model, or a local Ollama server.
- **Settings → Appearance → Theme** chooses **Light**, **Dark** or **Match Windows** (the default; Dark when Windows doesn't say). It applies to every Unstuck window as soon as you click **Save changes**, without a restart, and is remembered next time.
- **Optional AI:** put `GEMINI_API_KEY` in `.env` (free key: https://aistudio.google.com/apikey), and/or install Ollama and run `ollama pull gemma3:1b` (or `gemma3:4b` with 8 GB+ RAM), then set `OLLAMA_ENABLED=true`.

## Privacy and safety

- Unstuck never collects keystrokes, screenshots, browsing history, window titles or personal files.
- To pinpoint scripts, it reads the file name a script interpreter is running ("python.exe (leaky.py)"),
  never its folder or arguments, and nothing from other processes' command lines (docs/MONITORING.md).
- The Gemini agent sends Google the results of its checks: current readings (CPU %, memory, per-app CPU and
  memory use, drive free space, network verdicts), history only as statistics, startup apps, update KB numbers
  and dates, and uptime. App and startup-program names are replaced by "application A/B…" unless you turn on
  Settings → "Share process names with cloud AI"; drives are sent as letters. It also sends your problem description, with emails, links,
  paths, IP addresses and phone-like numbers redacted and cut to 500 characters (app names you type in it are
  replaced by the same aliases: names Unstuck knows and anything ending in ".exe"); your answers to the agent's
  questions; and a one-line recap of the previous finding. Never PIDs, paths, user or computer names, or network
  endpoints. The exact list is in docs/DIAGNOSIS.md. It is capped per message and per day, and each turn is
  audited by model, tool names and token count, never text.
- **Background investigations are off by default.** Only if you turn on "Let the Gemini agent investigate red
  alerts in the background", a red alert (CPU, memory or a drive staying in the red) starts one agent
  investigation without you opening the chat. It sends the same kind of results as above, plus a short
  system-written problem ("The laptop has been in the red for a few seconds: …" with the alert's readings; the
  busiest app is named only as "application A" unless you allowed sharing app names, and if that can't be done
  safely only the numbers are sent), and never a question for you. At most one per red episode, within the same daily token budget. Off, a red alert
  makes no cloud request until you open the chat.
- **The same rule holds for every request to Google**, not only the agent's: the Gemini wording added to a
  diagnosis (including a red alert's prepared card, whose text names the busiest app), AI ticket summaries
  (every field, the description included) and Voice mode. While "Share process names with cloud AI" is off,
  app names are sent only as "application A/B…" and are put back on this laptop; if a name can't be replaced
  safely, only the measurements (or a neutral sentence) are sent instead. In Voice mode, Gemini Live says
  "the app shown on screen" in place of an app name (in English, Sinhala or Tamil), and the name stays on
  screen; a reply whose names can't be hidden is shown but not spoken.
- **Limits of that protection** (it recognises the app names Unstuck measured or was told about, and any
  single word ending in ".exe", even inside a file path, plus that word's bare name elsewhere in the same
  text; it can't understand your words):
  - an app name Unstuck hasn't measured, typed without ".exe" (for example "Slack" when Slack isn't running),
    is not recognised, so it is sent as you typed it;
  - a measured app's short, plain name without ".exe" ("Teams" for Teams.exe) is recognised only written as
    measured, so "teams" in lower case is sent as typed (that keeps "my teams meeting" intact); longer or
    distinctive names ("chrome", "MsMpEng") are recognised in any case. A generic name that is an everyday
    word ("Update" for Update.exe, "Code", "Setup") is recognised only with ".exe", so "Windows Update" or
    "Code 43" are sent as written, and so is the bare word if it really meant that app;
  - a startup app's name of fewer than 3 letters ("Go") is not recognised, and a startup app's bracketed
    suffix ("Personal" in "Microsoft OneDrive (Personal)") is not treated as a name on its own;
  - an unknown app name of several words may be only partly replaced ("Adobe Desktop Service.exe" can reach
    Google as "Adobe Desktop application A"); a measured one is replaced whole even with extra spaces or a
    line break inside it, but a name spelled differently (a typo, a different word order) is not recognised;
  - a script's name in brackets after "python.exe" is replaced with it, including one level of brackets
    inside ("report (1).py"), but not deeper nesting, a detail that doesn't look like a file name, or the
    script's name without its extension ("leaky" for leaky.py);
  - a known app written inside a longer word ("slow.Teams.exe", "My-Teams.exe") is replaced whole but under
    its own alias, so one app can appear as two aliases; a few unusual letters (the Turkish dotted "İ") can
    stop a name from being recognised in another case;
  - file paths are removed before names are replaced: "C:\..." or "C:/..." paths (folders with spaces
    included, such as "C:\Program Files\..."), "%LOCALAPPDATA%\..." and "\\server\share\..." paths. A path
    in another form (no drive letter, e.g. "Users\bob\AppData"), a folder name of more than five words, a
    folder name containing a comma ("C:\Users\Smith, John\..."), or a last part with a space in it
    ("C:\Docs\my report.txt" leaves "report.txt", "C:\Users\John Smith" leaves "Smith") is not removed
    whole; other
    personal details are only removed in the forms Unstuck recognises (emails, links, IP addresses,
    phone-like numbers);
  - a ticket summary made from a diagnosis the local AI model (Ollama) worded is checked strictly: Ollama saw
    the real names, so after full-width letters are folded to plain ones, a sentence is sent only if no
    measured app's name remains in any case, it has no letters outside A-Z (so a Sinhala, Tamil or
    look-alike spelling is withheld), no word is spelled out letter by letter ("S l a c k"), and every word
    is one of Unstuck's own English words; otherwise that sentence is replaced by a note. This withholds many
    harmless sentences too, by design, and an app whose name is made only of words Unstuck itself uses
    (for example "Fast Copy") would still pass;
  - in Voice mode your own voice is sent to Google as audio, by design: only the replies it reads out are
    protected;
  - if a message has to be withheld because a name couldn't be replaced safely, the numbers in it are
    withheld with it.
- No action runs without explicit approval. Actions come from a fixed allow-list, never from AI-generated commands.
- Every action is written to an append-only audit log that the database itself enforces.
- API keys are read from the environment only and are redacted from logs.
- Local data (database, logs) stays in `data/`, which is git-ignored.

## Project layout

See [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) for the layer map, startup sequence and
migration rules, [docs/MONITORING.md](docs/MONITORING.md) for what is measured and how, [docs/DIAGNOSIS.md](docs/DIAGNOSIS.md) for rules, confidence and AI validation, [docs/ACTIONS.md](docs/ACTIONS.md) for the action registry, safety rules and approvals, [docs/VERIFICATION.md](docs/VERIFICATION.md) for before/after measurement, verdict rules and the productivity timer, [docs/VOICE.md](docs/VOICE.md) for voice engines and their real language support, [docs/TICKETS.md](docs/TICKETS.md) for tickets, metrics and baselines, and [docs/DEPENDENCIES.md](docs/DEPENDENCIES.md) for pinned versions.
