# Diagnostic engine

```text
user text ──► intent ──► evidence (≥10 s of monitoring) ──► 4 rules ──► diagnosis ──► safe action
                                                                │
                                         optional AI explanation (validated), Gemini → Ollama
```

The rule-based diagnosis is shown immediately and works fully offline. AI refinement runs
afterwards in the background. If it fails or is rejected, the rule-based diagnosis stays.
With a Gemini key, the optional [Gemini agent](#gemini-agent-appagent) can investigate first.

## Response schema (`app/diagnosis/schema.py`)

`Diagnosis` contains `issue_category`, `severity`, `likely_contributing_factor`,
`confidence`, `evidence` (each item has an `id` and is `observed` or `assumption`),
`ruled_out`, `recommended_action_id`, `action_params`, `explanation` and `limitations`.
Alongside these it records `language`, `source` (rules / gemini / ollama), `confidence_basis`
(the formula terms), `intents`, every rule's `findings`, `ai_notes`, `sampling_duration_s`
and `is_simulated`.

Categories, severities, rule IDs, action IDs and message keys are language-independent.
Only the rendered text is translated.

## Intent (`intent.py`)

Keyword matching in English, Sinhala and Tamil. English words mixed into Sinhala or Tamil
sentences are also matched. Intent only prioritises findings, adding one severity level
when choosing between them, and adds the "matches your description" confidence term. It
never creates a diagnosis without evidence. If you explicitly mention an area whose
measurements look normal, a limitation says so.

## Rules (`rules.py`)

| Rule | Triggers when | Severity | Contributing factor | Action |
| --- | --- | --- | --- | --- |
| A. Memory | RAM ≥ 85 %, or < 1 GB available (on ≥ 4 GB machines), or a memory-growth finding | ≥ 95 % or < 0.5 GB → high; ≥ 90 % → medium; fast growth (≥ 60 MB/min) → at least medium | growing process › one app ≥ 15 % of RAM › many apps | Close that app (never a protected process), otherwise IT ticket |
| B. CPU | average ≥ 75 % with ≥ 50 % of samples ≥ 80 %, or average ≥ 85 % | ≥ 95 % → high; ≥ 85 % → medium | one app ≥ 25 % of total CPU, otherwise general load | Close that app, otherwise IT ticket |
| C. Disk | system drive < 15 % or < 10 GB free | < 5 % / 3 GB → high; < 10 % / 6 GB → medium | low free space on C: | Clean temp files if ≥ 0.5 GB is reclaimable, otherwise IT ticket |
| D. Network | no adapter, no internet, DNS failure, or degraded (≥ 300 ms or ≥ 50 % failed attempts) | no network / no internet → high; ≥ 600 ms or ≥ 75 % failed → high; otherwise medium | the network state | Flush DNS for DNS failures, otherwise IT ticket |

- **Sustained load vs. spikes:** a high CPU peak with a low average is reported as "only
  brief spikes".
- **Network vs. local load:** if the network is unhealthy but CPU and memory are normal,
  "CPU and memory were normal" is listed as ruled out. If both are unhealthy, a limitation
  says either may contribute. If the network is healthy while the machine is loaded, the
  network is ruled out. An outage of only the test endpoint is not a problem.
- **Temp folder:** the disk rule measures the user temp folder only when the disk is
  actually low. It reads sizes and dates only, never file contents or names, and doesn't
  follow links. It stops after 3 s or 200,000 files. In demo mode a fixed simulated value
  is used instead.

## Confidence (`confidence.py`)

Computed from evidence by a fixed formula, **never by a language model**:

```text
triggered rule: 0.40 + 0.25·strength + 0.15·min(1, sampling_s/30)
                + 0.10·(matches description) + 0.05·min(2, corroborating facts)
                − 0.05·min(3, data problems)          clamped to [0.10, 0.95]
no issue found: 0.30 + 0.35·min(1, sampling_s/30) − 0.05·min(3, data problems)
                                                      clamped to [0.10, 0.65]
```

`strength` is how far the reading is past its threshold, from 0 to 1. Data problems are
failed metrics plus protected processes that couldn't be read. The terms are shown in the
tooltip on the confidence badge. Confidence is capped below 1 because measurements show
correlation, not proven causation.

## Recommended actions

Rules recommend at most one registry action:
- `close_app` for one large or CPU-heavy app;
- `end_leaking_process` for a process with steady memory growth;
- `clean_temp_files` when at least 0.5 GB of old temp files exist, otherwise
  `empty_recycle_bin` when the Recycle Bin holds at least 0.5 GB;
- `flush_dns` for DNS failures;
- otherwise `create_it_ticket`.

A recommendation is valid only if the ID is in the registry, is allowed for the category,
and its parameters pass the action's strict parameter model. Protected processes are never
recommended. What happens next (dry run, approval, re-validation, execution, audit) is
described in [ACTIONS.md](ACTIONS.md).

## AI providers (`app/ai/`)

| Provider | Where | Sees |
| --- | --- | --- |
| Gemini (`google-genai`, free-tier key in `GEMINI_API_KEY`) | Cloud | Redacted description (app names in it aliased like the facts, including every `.exe` app monitoring measured when the rules diagnosed, or only the measurements if that can't be done safely); English facts with process names replaced by "application A/B…" unless you allow sharing them; candidate categories and allowed actions |
| Ollama / Gemma (`OLLAMA_ENABLED=true`, e.g. `gemma3:1b` or `gemma3:4b`) | This laptop | The same request, with process names |

Never sent: PIDs, hostname, username, file paths, screenshots, raw process lists. The
description is redacted for emails, links, paths, IP addresses and phone-like numbers, and
cut to 500 characters.

Order (Settings → AI provider): **Automatic** tries Gemini, then Ollama, then rules.
**Gemini** or **Ollama** tries that provider, then rules. **Offline rules only** and
**Offline mode** never contact any AI.

Both providers must return JSON matching `AIAssessment` (structured-output mode).
`validate_assessment` **rejects** an answer when:

- the category is not one the rules found (or is "no issue" when they found something);
- the action is not in the registry, or not allowed for that category;
- it cites evidence IDs that don't exist, or cites none;
- it claims certainty ("root cause", "definitely", "proven", "the cause is", …);
- its text contains numbers that don't appear in the evidence (so translation can't change facts);
- it isn't written in Sinhala or Tamil script when that language was requested.

A rejected or failed answer falls through to the next provider, and finally to the
rule-based diagnosis. Each failure reason is kept in `ai_notes` and shown in the UI.
Severity, confidence, evidence and action parameters always come from the rules. The AI
only supplies the wording.

**Settings → Google Gemini → Test Gemini** sends one tiny request containing no laptop
data, to check the key and that the configured model exists on your free tier.

## Gemini agent (`app/agent/`)

Instead of wording the rules' result afterwards, Gemini can **investigate**: it calls read-only
tools that look at this laptop, then answers or asks you one short question. It is a
tool-calling loop (`loop.py`) bounded by code, and its conclusion is checked by the same rules
that decide everything else. It never runs anything: a fix it proposes is a normal fix card and
still needs **APPROVE FIX** (ACTIONS.md).

```text
your message ─► Gemini ─► tool ─► result ─► Gemini ─► … ─► finish ─► checked ─► diagnosis card
                  │                                │
                  └─ ask_user: one question, your reply continues the same investigation
```

### When it runs

All of these must hold, otherwise Unstuck uses the original flow (rules, then optional wording):

- **Settings → Google Gemini → Gemini agent** is on (default on; `UNSTUCK_AGENT_ENABLED`);
- a Gemini API key is set;
- the AI provider is **Automatic** or **Gemini**;
- Offline mode is off;
- today's token budget is not used up.

Greetings, "fix it" and similar replies are handled as before and never start the agent. When
the budget is used up, one note says so and the rules answer until local midnight.

### Tools and exactly what each sends to Gemini

Results are small, with numbers rounded to one decimal (the rules' confidence to two), and never
contain a PID, path, host name or user name. Process and startup-app names are replaced by
"application A/B…" (the same alias throughout a conversation) unless `UNSTUCK_SHARE_PROCESS_NAMES`
allows names. Your problem description is redacted (emails, links, paths, IP addresses,
phone-like numbers) and cut to 500 characters; your answers to the agent's questions are
redacted the same way. Redaction comes first (drive-letter paths with backslashes or forward slashes,
folders with spaces such as "C:\Program Files\" included, "%VARIABLE%\..." and "\\server\share" paths:
the user name inside goes with them), then app names in your own words get the same aliases, then the text
is cut (`app.ai.sanitize.cloud_text`). The names it knows: those the conversation already aliased (startup
apps included), the `.exe` processes monitoring sees now, and any single word ending in ".exe", whatever
characters it uses ("Notepad++.exe", "AT&T.exe"; a script interpreter's whole label, e.g.
"python.exe (leaky.py)", also unspaced or with one level of brackets inside the script name). Once such a
word is found, its bare name and script name are known for the rest of the text ("Spotify.exe … Spotify"),
with the same alias. A known
name of several words is matched across any whitespace ("GitHub  Desktop.exe", a line break, a
non-breaking space), invisible characters inside it are removed first, and ASCII word boundaries mean a Sinhala
or Tamil suffix can't hide one. A measured `.exe` name's stem ("Teams") is matched too: in any case if
it is long or distinctive ("chrome", "MsMpEng"), otherwise only as measured, so "my teams meeting" is
left alone; a generic stem that is an everyday word ("Update", "Code", "Setup") is never a name without
".exe", so "Windows Update" stays as written. A startup app's bracketed suffix is not a name on its own,
and a startup name shorter than 3 letters is not treated as one. An ".exe" word inside a path is noted
before the path is redacted, so its bare name is still replaced elsewhere. Windows' own pseudo-processes ("System", "Registry",
"Memory Compression") are never treated as app names in your words, even after a tool aliased one. If
the text can't be made safe, a neutral sentence is sent instead of your message, and the numbers in it
with it (`alias_names`, shared by every cloud path). Limits: an app Unstuck hasn't measured, typed
without ".exe", is not recognised; a short measured stem typed in another case ("teams") is not
recognised; an unknown name of several words may be only partly replaced ("Adobe Desktop
application A"); deeper nesting in a script name, or a script's name without its extension, is not
recognised; a generic stem ("Update") written without ".exe" is sent as written; a known app inside a longer
word ("My-Teams.exe") gets its own alias; a path without a drive letter, or whose last part contains a space
("C:\Users\John Smith"), is not removed whole. After a finished
investigation, the next message also carries a one-line
recap of the previous finding ("Previous finding: …"). Nothing else is sent.

Each new problem is investigated on fresh readings: when an investigation ends, either with
the agent's answer or with a fallback to the rules card, its history, its tool results, the
apps it listed, its disk scan, its steps, any open question and the problem text are forgotten
(`AgentSession.end_investigation`, `ToolBox.new_investigation`), so they can't support a fix, a
number or a step of the next one. Only the aliases (an alias names the same app all
conversation) and the recap of the last answered problem carry over. A question from the agent
does not end the investigation: your reply continues it.

| Tool | What it sends |
| --- | --- |
| `get_health_summary` | Latest CPU %, memory % and GB available/total, each drive's free GB, total GB and free % (drives as letters like `C:` or "drive N", never paths), network state |
| `get_metric_history` | CPU or memory over the last 30–600 s as statistics only: mean, max, p90, sample count, seconds covered. No raw series |
| `get_top_processes` | Up to 8 apps by CPU or memory: aliased name, CPU % of total CPU, memory MB, memory % of RAM, growth MB/min when a steady rise was seen, instance count. One row per app |
| `get_disk_details` | Drives as above, reclaimable old temp files (GB), Recycle Bin size (GB) and item count |
| `check_network` | Connectivity verdicts: state, latency, failed-attempt %, DNS and reference-site result, the last few checks. No endpoint or host |
| `get_startup_apps` | Aliased names of apps that start with Windows (at most 40). A name containing your user name or computer name is dropped |
| `get_recent_updates` | Windows update KB ids and install dates for the last 1–30 days |
| `get_uptime` | Hours since the laptop started |
| `run_rules` | The rules' result in English: categories found, main category, likely factor (aliased), recommended action id, confidence |

Three more calls end or shape the turn and read nothing: `propose_fix`, `ask_user`, `finish`.

### Guardrails (`validate.py`)

Nothing the model says is trusted. A rejected `propose_fix` or `finish` is explained to the model
once so it can correct itself. A second rejected `propose_fix` drops the fix: the investigation
goes on, and the card uses the rules' recommendation for the category it finishes with. A
second rejected `finish` ends the investigation with the rules card.

- **Fix:** only for a category the latest rules result measured. A process target must be an
  app `get_top_processes` returned in this investigation and must meet the rule's own
  threshold: **CPU ≥ 25 % of total CPU** or **memory ≥ 15 % of RAM** to close it; ending a
  leaking process needs the memory-growth finding for that app. Protected processes and
  Unstuck itself are never accepted. Other fixes (clean temp files, empty Recycle Bin, flush
  DNS) are only the one the rules themselves recommended for that category. Creating an IT
  ticket (`create_it_ticket`) is accepted for any category the rules found. A fix is only
  kept when `finish` picks the category it was accepted for.
- **Text:** every number must appear in a tool result or in your own words (within 0.5), no
  certainty claims ("root cause", "definitely", "proven", "the cause is", …), and Sinhala or
  Tamil answers must be mostly in that script with English copies of the summary, factor and
  explanation. Certainty words are matched in English only (the English text, and the English
  copies of a Sinhala or Tamil answer); Sinhala and Tamil lists would need review by native
  speakers.
- **Severity and confidence always come from the rules**, never from Gemini. The card shows
  the rules' evidence for the category (Gemini cites its tool results, not those facts).
- The agent's question and summary are turned back from aliases into real app names locally,
  after Gemini has answered. Gemini only ever sees the aliases.

### Limits

| Limit | Value |
| --- | --- |
| Tool calls per message | 8 (`propose_fix` counts; `finish` and `ask_user` don't). After 8 checks the agent must finish with what it has: further checks are not run, and its next call may only be `finish` (this is not a fallback) |
| Model calls per message | 6 (on the last one Gemini may only call `finish`) |
| Time per message | 45 s from sending, which includes waiting for the rules' measurements |
| Questions per conversation | 3 |
| Daily token budget | 300 000 by default (Settings → Daily token budget, 10 000–5 000 000; `UNSTUCK_AGENT_DAILY_TOKENS`) |

The budget is counted from `usage_metadata.total_token_count` of **every** Gemini response,
including empty ones and those of turns that fall back, is kept across restarts, and resets at
local midnight. Settings shows "Used today".

### Fallback

If the agent can't finish (timeout, the model-call limit reached, Gemini error or overload, an
answer that failed the checks twice, the budget used up) the chat shows one line with a short reason and
the **rules' diagnosis card**. The reply never waits beyond the 45 s limit plus a 15 s grace
for the rules' own measurements (about 60 s in the worst case, when those are slow too). After a
fallback there is **no second Gemini call** for the same message; a local Ollama model may
still word the card. The agent's own card is not re-worded afterwards. A fallback ends the
investigation: your next message starts a new one on fresh readings (any question the agent
had asked is dropped).

### Audit and tickets

Each agent turn writes `agent.turn`: the model, the tool names run, the tokens used and the
outcome (`finished`, `asked` or `fallback`). Never the text of your message, the question or the
answer. A ticket for a session the agent investigated includes the line "Investigated by the
Gemini agent: ...", listing the English labels of the checks it ran in that investigation (such
as "Looked at the busiest apps"), not tool names (TICKETS.md).

### Background agent (red alerts, `background.py`)

When a problem stays in the red (CPU >= 90 %, memory >= 92 % used or a drive >= 95 % full for 3 s; see
ARCHITECTURE.md), the same agent can investigate it **before you open the chat**, so the chat opens with
its result ready.

- **Opt-in, off by default:** Settings → Google Gemini → "Let the Gemini agent investigate red alerts in
  the background (sends redacted measurements to Google)" (`UNSTUCK_BACKGROUND_AGENT`, default `false`).
  It also needs everything in [When it runs](#when-it-runs) (the switch is greyed out while the Gemini
  agent switch is off). Off: no background cloud call; the offline rules prepare the card as before.
- **What it is told:** a system-written problem, "The laptop has been in the red for a few seconds:
  <the alert's message>", redacted like any message. The alert's busiest app follows the
  process-name setting: unless you allowed sharing app names with cloud AI, it is replaced by the same
  alias its tools use ("application A"); if that fails, or any part of the real name would remain, only
  the measurements are sent (for example "The CPU is at 96%."). Its rules guardrail is the rules' diagnosis of the
  alert's question (the Overview's "Ask Unstuck" sentence for that problem).
- **Non-interactive:** `ask_user` is not offered, so it never asks you anything.
- **Limits:** 6 tool calls, 4 model calls (on the last one Gemini may only call `finish`), and **30 s**
  from the start of the investigation, including the wait for the rules' measurements. Tokens count
  against the same daily budget as the chat.
- **Held to the red kind:** its category must be the alert's own (CPU → `high_cpu`, memory →
  `high_memory`, disk → `low_disk`). A different finding, even a valid one, is not used.
- **One per red episode:** only the first preparation of an episode may use the agent; the retries made
  while the rules don't see the problem yet use the rules only, and so does a preparation after critical
  alerts are switched off and on again during the same episode. Episodes are numbered: a result that
  arrives after its episode ended (an investigation may take 30 s) is ignored, so it can never appear as,
  or change, a later episode's card.
- **Fallback:** any other ending (limit, timeout, Gemini error, failed checks, a different category, no
  budget) silently gives today's rules-prepared card; the reason is only logged. The card reuses the
  rules' diagnosis the investigation already computed for its guardrail when it finished; only if it had
  not (or it failed) are the rules run once more.
- **Its own thread:** an investigation runs on a dedicated daemon thread, not Qt's shared thread pool, so
  the UI's short background jobs never queue behind it, and it never delays quitting.
- **The card:** its accepted `finish` and `propose_fix` are composed exactly as in the chat (severity,
  confidence and evidence from the rules), recorded as a session and dry-run. Opening the chat shows
  Unstuck's message, "While the laptop was in the red, the Gemini agent looked into it:" with the finished
  step list and the agent's summary, then the diagnosis and fix cards. **Opening the chat makes no new
  Gemini call** (the card is not re-worded). Nothing runs until you press APPROVE FIX.
- **Audit:** `agent.turn` with `background: true`, the model, tool names, tokens and the outcome
  (`finished`, `fallback`, `mismatch` for a different category, or `error`); never any text.

## Languages

Rule text comes from `app/i18n/catalog.py`, where every key exists in en/si/ta with the same
placeholders (enforced by tests). Facts are inserted as parameters, so numbers and names
are identical in every language. **The Sinhala and Tamil strings were written for this
prototype and need review by native speakers before production.** On Windows they render
with *Nirmala UI*, which ships with Windows 10 and 11.

## Persistence and audit

Real diagnoses are stored in `diagnostic_sessions`: the structured diagnosis plus its
evidence. Simulated (demo) diagnoses are audited but never stored. Audit events include
`assistant.message` (length and language only, not the text), `diagnosis.completed`,
`diagnosis.refined`, `agent.turn` (model, tool names, tokens, outcome), and the `action.*`
events described in ACTIONS.md.
