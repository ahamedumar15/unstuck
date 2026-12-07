# Unstuck

**An AI IT teammate that lives on your Windows laptop.**

![Platform](https://img.shields.io/badge/platform-Windows%2010%20%7C%2011-0078D6)
![Python](https://img.shields.io/badge/python-3.11%2B-3776AB)
![UI](https://img.shields.io/badge/UI-PySide6-41CD52)
![AI](https://img.shields.io/badge/AI-optional-6E56CF)

Describe a laptop problem in **English, Sinhala or Tamil**. Unstuck collects real local
performance data, explains the likely causes (keeping observed evidence separate from
assumptions), proposes **one safe fix**, and runs it **only after you approve**. It then
measures whether things actually improved. If they didn't, it drafts an evidence-backed
IT ticket.

Everything runs locally. AI is optional: add a free Gemini key or a local Ollama/Gemma
model, or rely on the rule-based engine, which always works offline.

---

## Contents

- [Highlights](#highlights)
- [How it works](#how-it-works)
- [Getting started](#getting-started)
- [Configuration](#configuration)
- [Using Unstuck](#using-unstuck)
- [Privacy and safety](#privacy-and-safety)
- [Architecture and documentation](#architecture-and-documentation)
- [Development status](#development-status)

---

## Highlights

| | |
| --- | --- |
| **Evidence first** | Diagnoses are built from measured CPU, memory, disk, network and process data, with a documented confidence score. |
| **Human in the loop** | Fixes come from a fixed allow-list, are shown as a dry run, and run only when you press **APPROVE FIX**. |
| **Verified outcomes** | Every fix is followed by a before/after measurement and a verdict: **Improved**, **Unresolved** or **Inconclusive**. |
| **Investigation agent** | With a Gemini key, an agent runs read-only checks on the laptop, may ask one short question, and shows each step it took. |
| **Multilingual voice** | Type or talk hands-free in English, Sinhala or Tamil through Gemini Live Voice mode. |
| **IT handoff** | When a problem can't be solved locally, Unstuck drafts an IT ticket from the recorded session and exports it as Markdown or JSON. |
| **Privacy by design** | No keystrokes, screenshots or personal files. App names are aliased before anything reaches the cloud. |
| **Works offline** | The rule engine needs no network and no AI provider. |

## How it works

```mermaid
flowchart LR
    A[Describe the problem] --> B[Measure the laptop]
    B --> C["Diagnose<br/>rules ± AI"]
    C --> D[Dry-run fix card]
    D --> E{You approve?}
    E -- yes --> F[Run allow-listed action]
    E -- no --> X([Nothing runs])
    F --> G[Verify before / after]
    G -- Improved --> H([Done])
    G -- Unresolved --> T[Draft IT ticket]
    C -- no safe fix --> T
```

1. **Monitor.** A background service samples system health continuously and stores it locally.
2. **Diagnose.** Rules identify the likely cause; Gemini or Ollama may add wording or investigate, but the
   rules check every fix and number they propose, and severity and confidence always come from the rules.
3. **Approve.** You see exactly what will run before anything happens.
4. **Act.** The action runs with your normal user rights and is written to an append-only audit log.
5. **Verify.** Unstuck measures for about 30 seconds and compares with readings taken just before the fix. A fix
   that merely ran successfully is never reported as "fixed".
6. **Escalate.** If the problem persists, a ticket is prepared from the recorded evidence.

## Getting started

### Requirements

- Windows 10 or 11
- Python 3.11 or newer (developed on 3.14)
- No paid services

### Installation

From the project root in PowerShell:

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install --upgrade pip
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
Copy-Item .env.example .env      # optional; edit to add keys
```

Or run the whole setup in one step:

```powershell
powershell -ExecutionPolicy Bypass -File scripts\setup.ps1
```

To have replies read aloud with installed Windows voices, also install the optional voice package:

```powershell
.\.venv\Scripts\python.exe -m pip install -r requirements-voice.txt
```

### Running

| Command | What it does |
| --- | --- |
| `.\.venv\Scripts\python.exe run.py` | Start the desktop app |
| `.\.venv\Scripts\python.exe run.py --background` | Start only the floating icon and tray, without the dashboard |
| `.\.venv\Scripts\python.exe run.py --check` | Headless health check (exit code `0` = healthy) |
| `.\.venv\Scripts\python.exe -m pytest` | Run the test suite |

### Enabling AI (optional)

- **Gemini:** put `GEMINI_API_KEY` in `.env` (free key: <https://aistudio.google.com/apikey>).
- **Ollama:** install Ollama, run `ollama pull gemma3:1b` (or `gemma3:4b` with 8 GB+ RAM), then set
  `OLLAMA_ENABLED=true`.

Use **Settings → Test Gemini / Test connection** to check either provider.

## Configuration

All settings are environment variables. They can also be placed in `.env`, but real environment
variables take precedence. See [.env.example](.env.example).

Precedence: `defaults < environment / .env < saved preferences (Settings page)`. Changes made on the
Settings page are saved locally and override environment values. The API key can only be set in the
environment or `.env`.

<details>
<summary><strong>AI providers</strong></summary>

| Variable | Default | Purpose |
| --- | --- | --- |
| `UNSTUCK_AI_PROVIDER` | `auto` | `auto`, `gemini`, `ollama` or `rules` |
| `GEMINI_API_KEY` | *(empty)* | Optional free-tier Gemini key |
| `GEMINI_MODEL` | `gemini-3.5-flash-lite` | Gemini model name (fast, and the most reliably available on the free tier in testing) |
| `GEMINI_FALLBACK_MODEL` | `gemini-3.8-flash` | Tried if the main model is unavailable or overloaded (empty disables) |
| `OLLAMA_ENABLED` | `false` | Use a local Ollama server |
| `OLLAMA_URL` | `http://localhost:11434` | Ollama endpoint |
| `OLLAMA_MODEL` | `gemma3:4b` | Local model name |
| `UNSTUCK_OFFLINE_MODE` | `false` | Never contact any AI service |
| `UNSTUCK_SHARE_PROCESS_NAMES` | `false` | Allow process names to be sent to cloud AI |

</details>

<details>
<summary><strong>Investigation agent</strong></summary>

| Variable | Default | Purpose |
| --- | --- | --- |
| `UNSTUCK_AGENT_ENABLED` | `true` | Let Gemini investigate with read-only tools (needs a Gemini key) |
| `GEMINI_AGENT_MODEL` | *(empty)* | Model for the investigation agent (empty = `GEMINI_MODEL`) |
| `UNSTUCK_AGENT_DAILY_TOKENS` | `300000` | Daily token budget for the agent (10 000–5 000 000); resets at local midnight |
| `UNSTUCK_BACKGROUND_AGENT` | `false` | Let the agent investigate red alerts in the background (opt-in; sends redacted measurements to Google) |

</details>

<details>
<summary><strong>Voice</strong></summary>

| Variable | Default | Purpose |
| --- | --- | --- |
| `UNSTUCK_SPEAK_REPLIES` | `false` | Read replies to typed messages aloud when a Windows voice exists for the language |
| `GEMINI_VOICE_MODE_ENABLED` | `false` | Allow Voice mode (streams your voice to Google Gemini while it is open) |
| `GEMINI_VOICE_MODEL` | `gemini-3.8-live` | The Gemini Live model used by Voice mode |

</details>

<details>
<summary><strong>Monitoring, verification and productivity</strong></summary>

| Variable | Default | Purpose |
| --- | --- | --- |
| `UNSTUCK_NETWORK_CHECKS` | `true` | Periodic TCP connectivity checks |
| `UNSTUCK_NETWORK_TEST_HOST` | `www.msftconnecttest.com` | Connectivity test endpoint |
| `UNSTUCK_NETWORK_TEST_PORT` | `80` | Test endpoint port |
| `UNSTUCK_VERIFY_WINDOW_S` | `30` | Seconds to measure after a fix before the verdict (15–120) |
| `UNSTUCK_BASELINE_MINUTES` | *(not set)* | Your own measured time to resolve an issue without Unstuck (never guessed) |
| `UNSTUCK_BASELINE_INTERACTIONS` | *(not set)* | Optional: steps that took without Unstuck |

</details>

<details>
<summary><strong>General, storage and logging</strong></summary>

| Variable | Default | Purpose |
| --- | --- | --- |
| `UNSTUCK_LANGUAGE` | `en` | `en`, `si` or `ta` |
| `UNSTUCK_DEMO_MODE` | `false` | Demo mode |
| `UNSTUCK_DATA_DIR` | `data/` | Database and logs location |
| `UNSTUCK_DB_PATH` | `<data>/unstuck.db` | SQLite file |
| `UNSTUCK_LOG_DIR` | `<data>/logs` | JSON-lines log files |
| `UNSTUCK_LOG_LEVEL` | `INFO` | Log verbosity |

</details>

## Using Unstuck

### Floating icon and tray

Unstuck keeps a small round "AI" icon on your desktop (drag it to any screen edge; it remembers where) and a
tray icon. Click either to open the chat popup from any app. Right-click for **Open chat**, **Open dashboard**,
**Settings** and **Quit Unstuck**. Closing the dashboard only hides it; the app keeps running until you quit from
that menu. A second launch simply opens the running copy's chat.

**Health dot.** It reacts immediately to a single reading:

| Level | CPU | Memory | System drive (C:) full | Other drive full |
| --- | --- | --- | --- | --- |
| Amber | ≥ 70% | ≥ 80% | ≥ 85% | ≥ 85% |
| Red | ≥ 90% | ≥ 92% | ≥ 95% | never (stays amber) |

Other drives, such as USB sticks, SD cards and data drives, are shown but never turn the dot red: the diagnosis
rules and fixes work on the system drive, so a red alert for another drive could never get a fix card.

**Red alerts.** When a red level persists for **3 seconds**, the icon glows red (pulsing gently until you open the
chat, then steady until the problem clears) and Unstuck prepares a diagnosis and fix card in the background using
its offline rules (retrying for up to about 45 seconds if the rules don't see the problem yet). Click the icon and
the chat opens as a fresh conversation with the card ready to approve or reject. The Gemini wording is added when
you open it.

If you enable **Settings → Google Gemini → "Let the Gemini agent investigate red alerts in the background"**
(off by default), the Gemini agent investigates on its own instead, without asking you anything, and the chat
opens with its step list, summary and fix card. If it can't finish, the offline rules prepare the card as usual.

**Settings → Desktop** chooses floating icon + tray, tray only, or off (in which case closing the dashboard quits),
toggles the red glow and the prepared fix, and can start Unstuck with Windows.

### Dashboard

- **Navigation.** Use the sidebar or `Ctrl+1` … `Ctrl+6`. Below 1100 px the sidebar collapses to icons.
  **Ask Unstuck** at the top of the sidebar opens the chat.
- **Overview → Diagnose my laptop** opens the chat popup. Press `Enter` to send, `Shift+Enter` for a new line.
  A diagnosis takes a few seconds (it waits for at least 10 s of measurements). Hover over the confidence badge to
  see how it was computed.
- **Overview → Instant fixes** lists problems measured right now, each with its dry run. **Approve fix** is the one
  click that runs it, followed by verification. **Details** shows the full dry run; **Ask Unstuck about this** opens
  the assistant. When nothing is wrong, it says so.
- **Device Health** shows live charts, disks, network verdicts, processes (by CPU or memory) and memory-growth
  findings. Select a process and use **Close selected app…** to preview a graceful close.
- **Productivity** (`Ctrl+6`) shows measured metrics. Enter your team's survey baselines there; time saved is only
  estimated against them.

### Gemini investigation agent

With a Gemini key, the provider set to Automatic or Gemini, and Offline mode off, a message that describes a
problem starts an investigation. A short live list shows what Unstuck is checking ("Looked at the busiest apps",
…), followed by a summary and the usual diagnosis card.

- **Read-only checks:** health, CPU and memory history, busiest apps, disks, network, startup apps, recent Windows
  updates, uptime and Unstuck's own rules.
- **Questions:** it may ask one short question first (answer it like any message, "yes" included), at most 3 per
  conversation.
- **Never executes:** a fix it suggests is a normal card, and only **APPROVE FIX** runs it.
- **Bounded:** 8 tool calls, 6 model calls and 45 s per message; 300 000 tokens per day by default.
- **Graceful fallback:** on timeout, limit, Gemini error or exhausted budget, a one-line note names the reason and
  the offline rules' diagnosis is shown instead.

**Settings → Google Gemini** has the agent switch, the daily token budget and **Used today**. See
[docs/DIAGNOSIS.md](docs/DIAGNOSIS.md).

### Fixes and verification

Diagnoses end in a dry-run card. **APPROVE FIX** runs only that action from a fixed allow-list, with your normal
user rights and full auditing:

- close an app gracefully
- end a leaking process
- clean old temp files
- empty the Recycle Bin
- flush DNS

Under every executed fix, a live timeline shows the measurement in progress, then a before / after / difference
table, the verdict and the reasoning. A productivity timer measures the time from your first message to the
verified result and compares it only with a baseline you measured yourself (**Settings → Verification &
productivity**). See [docs/ACTIONS.md](docs/ACTIONS.md) and [docs/VERIFICATION.md](docs/VERIFICATION.md).

### Voice

Press the microphone in the chat popup's text box (or `Ctrl+M`) to open **Voice mode**, a hands-free conversation
with an animated orb on Gemini Live. Choose English, Sinhala or Tamil in the popup's ⋮ menu first.

- The first time, it asks "Turn on Voice mode?": it streams your voice, and the replies it reads out, to Google
  while open. The setting is under **Settings → Voice**.
- Unstuck answers out loud with a short summary; the fix card and **APPROVE FIX** button appear in the chat as
  usual. "Fix it" shows the suggested fix again, but only the button runs it.
- Unless you share process names, it says "the app shown on screen" instead of an app's name.
- **Speak replies** reads replies to typed messages using installed Windows voices (requires
  `requirements-voice.txt`). There is no Sinhala Windows voice, so Sinhala replies stay text.

See [docs/VOICE.md](docs/VOICE.md).

### IT tickets

When a fix doesn't help, or there is no safe fix, press **Prepare IT ticket**. Four short questions about how
the problem looks to you appear (tap an answer, or skip them all). Review the ticket on **IT Tickets**, then copy
it or export it as Markdown or JSON into your helpdesk.

- Tickets are built from the recorded session: evidence, approvals, results and verification. An optional Gemini
  summary never changes any fact.
- Tickets are local drafts. **Unstuck never submits them anywhere.**
- For 14 days, Unstuck keeps watching for the same problem and notes each recurrence on the ticket.
- When IT reports a fix, press **IT says it's fixed – check now**. Unstuck measures again and closes the ticket as
  verified fixed only if the problem is measurably gone.

See [docs/TICKETS.md](docs/TICKETS.md).

### Demo mode

Demo mode switches to a simulation clearly marked **DEMO DATA**. Start and stop scenarios on Device Health.
Nothing is executed or saved.

### Appearance

**Settings → Appearance → Theme** chooses **Light**, **Dark** or **Match Windows** (the default; Dark when
Windows doesn't say). It applies to every Unstuck window as soon as you click **Save changes**, without a restart,
and is remembered next time.

## Privacy and safety

### Core guarantees

- **No intrusive collection.** Unstuck never collects keystrokes, screenshots, browsing history, window titles or
  personal files.
- **Minimal script detail.** To pinpoint scripts it reads only the file name an interpreter is running
  ("python.exe (leaky.py)"), never its folder or arguments, and nothing from other processes' command lines
  (see [docs/MONITORING.md](docs/MONITORING.md)).
- **Approval required.** No action runs without explicit approval. Actions come from a fixed allow-list, never
  from AI-generated commands.
- **Tamper-resistant audit.** Every action is written to an append-only audit log enforced by the database.
- **Secrets protected.** API keys are read from the environment only and are redacted from logs.
- **Local storage.** The database and logs stay in `data/`, which is git-ignored.

### What is sent to Google

The Gemini agent sends the results of its checks:

- current readings (CPU %, memory, per-app CPU and memory use, drive free space, network verdicts);
- history only as statistics;
- startup apps, update KB numbers and dates, and uptime;
- your problem description, with emails, links, paths, IP addresses and phone-like numbers redacted, and cut to
  500 characters;
- your answers to the agent's questions, and a one-line recap of the previous finding.

App and startup-program names are replaced by "application A/B…" unless you enable **Settings → "Share process
names with cloud AI"**. Drives are sent as letters. **Never sent:** PIDs, paths, user or computer names, or network
endpoints. Requests are capped per message and per day, and each turn is audited by model, tool names and token
count only, never text. The exact list is in [docs/DIAGNOSIS.md](docs/DIAGNOSIS.md).

**The same rule applies to every request to Google**, including the Gemini wording added to a diagnosis (and to a
red alert's prepared card), AI ticket summaries (every field, the description included) and Voice mode. While name
sharing is off, app names are sent only as aliases and restored on the laptop. If a name can't be replaced safely,
only the measurements (or a neutral sentence) are sent. In Voice mode, Gemini Live says "the app shown on screen"
in place of an app name, and a reply whose names can't be hidden is shown but not spoken.

### Background investigations

**Off by default.** Only when you enable background investigations does a red alert (CPU, memory or the system drive
staying in the red) start an agent investigation without you opening the chat. It sends the same kind of results as above,
plus a short system-written problem statement containing the alert's readings. The busiest app is named only as
"application A" unless you allowed sharing app names, and if that can't be done safely only the numbers are sent.
It never asks you a question, runs at most once per red episode, and uses the same daily token budget. When the
setting is off, a red alert makes no cloud request until you open the chat.

<details>
<summary><strong>Known limits of name protection</strong></summary>

Protection recognises the app names Unstuck has measured or been told about, and any single word ending in
".exe" (even inside a file path), plus that word's bare name elsewhere in the same text. It does not understand
language, so:

- An app name Unstuck hasn't measured, typed without ".exe" (for example "Slack" when Slack isn't running), is not
  recognised and is sent as typed.
- A measured app's short, plain name without ".exe" ("Teams" for Teams.exe) is recognised only as written when
  measured, so "teams" in lower case is sent as typed (keeping "my teams meeting" intact). Longer or distinctive
  names ("chrome", "MsMpEng") are recognised in any case. A generic name that is an everyday word ("Update" for
  Update.exe, "Code", "Setup") is recognised only with ".exe", so "Windows Update" or "Code 43" are sent as
  written, as is the bare word even if it meant that app.
- A startup app's name of fewer than 3 letters ("Go") is not recognised, and a bracketed suffix ("Personal" in
  "Microsoft OneDrive (Personal)") is not treated as a name on its own.
- An unknown multi-word app name may be only partly replaced ("Adobe Desktop Service.exe" can reach Google as
  "Adobe Desktop application A"). A measured one is replaced whole even with extra spaces or a line break inside
  it, but a different spelling (a typo, a different word order) is not recognised.
- A script's name in brackets after "python.exe" is replaced, including one level of nested brackets
  ("report (1).py"), but not deeper nesting, a detail that doesn't look like a file name, or the script name
  without its extension ("leaky" for leaky.py).
- A known app written inside a longer word ("slow.Teams.exe", "My-Teams.exe") is replaced whole but under its own
  alias, so one app can appear as two aliases. A few unusual letters (the Turkish dotted "İ") can prevent case-
  insensitive recognition.
- File paths are removed before names are replaced: `C:\...` or `C:/...` paths (including folders with spaces such
  as `C:\Program Files\...`), `%LOCALAPPDATA%\...` and `\\server\share\...`. A path in another form (no drive
  letter, e.g. `Users\bob\AppData`), a folder name of more than five words, a folder name containing a comma
  (`C:\Users\Smith, John\...`), or a last segment containing a space (`C:\Docs\my report.txt` leaves
  `report.txt`; `C:\Users\John Smith` leaves `Smith`) is not removed whole. Other personal details are removed only
  in the recognised forms (emails, links, IP addresses, phone-like numbers).
- A ticket summary made from a diagnosis worded by the local model (Ollama) is checked strictly, because Ollama saw
  the real names. After full-width letters are folded to plain ones, a sentence is sent only if no measured app's
  name remains in any case, it contains no letters outside A–Z (so Sinhala, Tamil or look-alike spellings are
  withheld), no word is spelled out letter by letter ("S l a c k"), and every word is one of Unstuck's own English
  words. Otherwise the sentence is replaced by a note. This withholds many harmless sentences by design, and an app
  whose name consists only of words Unstuck itself uses (for example "Fast Copy") would still pass.
- In Voice mode your own voice is sent to Google as audio, by design; only the replies it reads out are protected.
- If a message is withheld because a name couldn't be replaced safely, the numbers in it are withheld with it.

</details>

## Architecture and documentation

![Unstuck architecture: the interface, the five-step core pipeline (Monitor, Diagnose, Approve & fix, Verify, Escalate), support services, local data and OS, and the optional AI providers behind the privacy boundary](docs/images/architecture.png)

Everything left of the privacy boundary runs and is stored on the laptop. The optional AI providers (Gemini API,
Gemini Live, Ollama) are off by default and only ever receive aliased, redacted data through the AI gateway.

Unstuck is a Python desktop application built on PySide6, with SQLite for local storage and `psutil` for system
measurements. Dependencies point inward (`ui → core → database`); the core never imports Qt, so everything except
widgets is testable headlessly.

```
app/
├── core/          Bootstrap, event bus, shared models, logging, health checks
├── config.py      Typed settings from env / .env
├── database/      SQLite, versioned migrations, repositories
├── monitoring/    Collectors, background service, evidence snapshots
├── diagnosis/     Intent detection, rules, confidence, engine
├── agent/         Gemini investigation agent, tools, guardrails, budget
├── ai/            Gemini and Ollama providers, sanitised requests
├── actions/       Allow-listed actions, dry runs, approvals, executor
├── verification/  Before/after windows, comparison rules, verdicts
├── tickets/       Ticket facts, templates, AI summary, export
├── metrics/       Productivity timer and dashboard metrics
├── voice/         Microphone, Gemini Live, playback, Windows voices
├── i18n/          English / Sinhala / Tamil catalogs
├── demo/          Demo data and scenario simulator
└── ui/            Dashboard, chat popup, floating launcher, tray
```

| Document | Covers |
| --- | --- |
| [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) | Layer map, startup sequence, migration rules |
| [docs/MONITORING.md](docs/MONITORING.md) | What is measured and how |
| [docs/DIAGNOSIS.md](docs/DIAGNOSIS.md) | Rules, confidence, AI validation, the investigation agent |
| [docs/ACTIONS.md](docs/ACTIONS.md) | Action registry, safety rules, approvals |
| [docs/VERIFICATION.md](docs/VERIFICATION.md) | Before/after measurement, verdict rules, productivity timer |
| [docs/VOICE.md](docs/VOICE.md) | Voice engines and their real language support |
| [docs/TICKETS.md](docs/TICKETS.md) | Tickets, metrics and baselines |
| [docs/DEPENDENCIES.md](docs/DEPENDENCIES.md) | Pinned dependency versions |

### Testing

```powershell
.\.venv\Scripts\python.exe -m pytest
```

GUI tests are marked `gui` and run offscreen through `pytest-qt`.

## Development status

**Current phase: 8 — Gemini investigation agent.**

| Phase | Milestone |
| --- | --- |
| 0 | Configuration, core bootstrap, database and migrations |
| 1 | Desktop shell: dashboard, chat popup, floating launcher, tray, demo mode |
| 2 | Local monitoring service and evidence snapshots |
| 3 | Rule-based diagnosis, confidence, multilingual catalog, optional AI providers |
| 4 | Allow-listed actions with dry runs, approvals and auditing |
| 5 | Verification engine and productivity timer |
| 6 | Multilingual voice: Gemini Live Voice mode and spoken replies |
| 7 | IT handoff tickets and productivity metrics |
| 8 | Gemini investigation agent with read-only tools and background investigations |
