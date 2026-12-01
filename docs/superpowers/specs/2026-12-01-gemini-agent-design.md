# Gemini investigation agent (design)

Date: 2026-12-01 · Status: draft for approval · Hackathon track: **Future of Work** (Track 4)

## Why

Judging weights: Impact 25 %, **Use of Google AI and technical depth 25 %**, Innovation 20 %, Working
prototype 15 %, Presentation 10 %, Responsible AI 5 %. Today Gemini only rewords a diagnosis the rules have
already made (`engine.refine`), so the app reads as "a rule engine with an AI paraphrase". The chat is one-shot:
it can't dig further, ask a follow-up, or hold a conversation.

This change makes **Gemini the agent that investigates the laptop**, using the app's measurements as tools, and
turns the existing rules and safety layer into its **guardrails**. The story for the video:

> When your laptop slows you down, Unstuck's Gemini agent investigates, fixes it with your approval, and proves the
> fix worked. If it can't, it does the IT busywork for you.

## Phases

- **Phase 1 (option 1): agent in the chat.** Multi-turn, tool-using, can ask a follow-up, proposes one
  allow-listed fix. Ends in the existing diagnosis card → dry-run card → approval → verification → ticket flow.
- **Phase 2 (option 2): background agent.** When the icon glows red, the same agent investigates on its own (no
  questions to the user) and has the summary and fix card ready when the chat opens.

Each phase gets its own implementation plan; phase 2 reuses phase 1's agent loop.

## Goals

- Gemini decides what to check, calls read-only tools, explains what it found, and proposes a fix.
- Every claim is grounded: numbers must come from tool results; the fix must pass the same checks as today.
- The user sees the investigation as it happens (a live step list), which is also the demo moment.
- Everything after the proposal (dry run, approval, execution, verification, tickets, productivity metrics)
  works unchanged.
- Without Gemini (no key, offline mode, rules-only setting, quota/budget exhausted, error, timeout, rejected
  answer), the app behaves exactly as today.

## Non-goals

- The agent never executes anything. Only the existing **APPROVE FIX** button runs an action.
- No new action types. The action registry is unchanged.
- No Ollama/Gemma agent: local models keep today's wording-only role (tool calling with small local models is
  unreliable). Gemma stays the private/offline option and is named as such in the docs.
- No Gemini Live tool calling in phase 1. Voice mode already sends what you say to the chat (`send(transcript=…)`),
  so spoken problems get the agent too, and the spoken reply is the agent's summary.
- No reading of file contents, browsing history, window titles, event-log message text, or anything outside the
  tools below.

## Anti-goals (a failure even if it works)

- The agent closes or proposes closing an app when the rules' measurements don't show the problem.
- The agent states a number that no tool returned, or claims certainty ("the root cause is…").
- A demo stalls: a slow or failing Gemini must never leave the chat spinning (hard timeout → rules).
- A runaway loop burns the credit (hard per-turn, per-conversation and daily budgets).

## Approaches considered

1. **Agent in the chat (chosen, phase 1).** Biggest gain in Google AI use and depth, clearest demo.
2. **Background agent (chosen, phase 2).** On theme ("automating busywork"), reuses the loop from 1.
3. IT-side agent only (rejected): mostly text output, little scoring impact.

Within (1), the loop is a **manual function-calling loop** with the `google-genai` SDK (installed: 3.6.1), not the
SDK's automatic function calling, so every call is validated, audited, budget-counted and shown in the UI.

## Phase 1 design

### Flow of one user message

```text
user message ──► (fix request / smalltalk handled as today)
             ──► agent available? ── no ──► today's rules flow (diagnose → card → refine)
                      │ yes
                      ▼
   rules diagnosis computed in the background at the start (guardrail + fallback, needs ≥10 s of samples)
                      │
   Gemini loop: model → tool calls → results → model …   (live step list in the chat)
                      │
   ends with one of:  finish(...)       → validated → diagnosis card (+ dry-run card if a fix was accepted)
                      ask_user(question) → question shown; the next message continues the same investigation
                      failure/timeout/budget/rejected → rules diagnosis card, with a one-line note why
```

### Conversation state

- While an agent question (`ask_user`) is pending, the next message is **always** the answer: the small-talk and
  fix-request filters are skipped ("yes", "go ahead" are answers). A new conversation clears the pending question.
- Each continued turn re-runs the rules on the original problem plus the answers so far; the **latest** rules
  result is the guardrail the validator checks against.
- The 45 s limit runs from the message being sent and includes waiting for the rules' samples. The agent starts
  calling tools at once; only `run_rules`, `propose_fix` and `finish` wait for the rules result.

### What the agent decides on the card, and what stays from the rules

- **Category:** any category the rules found (not only their main one), or no issue / not enough data when they
  found nothing.
- **Fix:** from `propose_fix` if accepted. If the agent proposes nothing, or its proposal is rejected twice, the
  card follows the rules' recommendation for the chosen category (fix or IT-ticket offer), exactly as today.
- **Process target:** any process returned by `get_top_processes` that itself meets the rule's own threshold for
  that category (CPU: ≥ 25 % of total CPU; memory: ≥ 15 % of RAM or a memory-growth finding), never a protected
  process. So the agent may choose differently from the rule, but never an app the measurements don't support.
- **Card text:** the agent's validated factor and explanation replace the rule wording on the card (as `_merge`
  does today); the rules' English text stays in the record for tickets. Severity and confidence stay the rules'.

### Language

`finish` returns `summary`, `factor`, `explanation` in the user's language plus `summary_en`, `factor_en`,
`explanation_en` (si/ta only), like today's `AIAssessment`; the same script and number checks apply to each.
Tool results are never shown raw: the evidence list keeps the rules' localized facts, and the step list
("Checked …") uses catalog keys per tool in en/si/ta.

### Fallback

After an agent failure (timeout, budget, error, double rejection) the rules card is shown **without** another
Gemini call (no `refine`); a local Ollama refinement still runs if Ollama is enabled. Fallback tokens already spent
count against the budget.

### Tools (read-only, small JSON results, each result gets an id like `t3`)

| Tool | Returns | Source |
| --- | --- | --- |
| `get_health_summary()` | CPU %, memory % and GB available, each drive's free GB / %, network state | monitor store snapshot |
| `get_metric_history(metric, seconds)` | mean, max, p90, sample count, seconds covered (no raw series). metric ∈ cpu, memory; seconds ≤ 600 | monitor store |
| `get_top_processes(sort_by, limit)` | aliased name, CPU % of total, memory MB, memory growth MB/min if known; sort_by ∈ cpu, memory; limit ≤ 8 | monitor store + memory-growth findings |
| `get_disk_details()` | per drive free/total; reclaimable old temp files and Recycle Bin size | evidence + existing scanners |
| `check_network()` | latest connectivity verdicts (state, latency, failed-attempt %) | monitor store |
| `get_startup_apps()` **new** | aliased names of apps that start with Windows (Run keys + Startup folder), names only | new Windows probe |
| `get_recent_updates(days)` **new** | Windows updates installed in the last ≤ 30 days: KB id and date | new probe (`Get-HotFix`) |
| `get_uptime()` **new** | hours since last boot | psutil |
| `run_rules()` | today's rule diagnosis summary: categories found, factor, recommended action, confidence | `engine.diagnose` result |
| `propose_fix(action_id, params, reason, evidence_ids)` | `accepted` or a rejection reason the model can act on | validator (below) |
| `ask_user(question)` | ends the turn; the question is shown to the user | — |
| `finish(summary, category, evidence_ids, limitations)` | ends the turn | — |

Process and startup-app names are aliased ("application A") unless *share process names* is on, exactly as today
(`SubjectAliaser`); aliases are reversed locally before display.

### Guardrails (validator)

- **propose_fix**: action must be in the registry, allowed for the category (`is_eligible`), its params must pass
  the action's strict parameter model, **and the rules must have found that category** (the rule finding is the
  measured precondition). A process target must be one returned by `get_top_processes` (no invented PIDs/names).
  The existing dry run then re-checks everything (protected processes, etc.) as today.
- **finish**: category must be one the rules found, or `no_issue_detected` / `insufficient_data` when they found
  nothing; cited evidence ids must exist; text must pass the existing checks (no unsupported numbers, now checked
  against all tool results; no certainty words; right script for si/ta).
- Severity and confidence still come from the rules' formula, never from the model.
- A rejected `finish` gets **one** corrective retry (the rejection reason is sent back as a tool result); a second
  rejection falls back to the rules card with the reason in `ai_notes`.

### Limits and budget

- Per user message: ≤ 8 tool calls, ≤ 6 model calls, **45 s** wall-clock. After 8 tool calls (or on the last
  model call) the model may only call `finish`; running out of model calls or time falls back. (Changed during
  the build after a real run hit the tool cap before finishing.)
- Per conversation: ≤ 3 follow-up questions; conversation memory = this chat's agent turns (reset by "new
  conversation").
- **Daily token budget** (Settings, default 300 000 tokens, counted from `usage_metadata`, persisted in
  `user_preferences`, resets at local midnight). When reached: rules only, with a note, until reset.
- Model: new setting `GEMINI_AGENT_MODEL`, default = `GEMINI_MODEL`; the existing fallback model and retry rules
  apply (`GeminiProvider._call`).

### UI

- A **step list** inside the assistant reply while it works, e.g. "Checked CPU over the last 5 min · Looked at the
  busiest apps · Checked apps that start with Windows". Steps are catalog-keyed per tool (en/si/ta).
- The final reply: the agent's summary, then the existing diagnosis card (source shown as "Gemini agent") and the
  dry-run card when a fix was accepted. The diagnosis card's evidence list shows the cited tool results.
- `ask_user` shows as a normal assistant message; quick-reply chips are not required.
- The spoken reply (Speak replies / Voice mode) is the agent's summary.

### Privacy

Same rules as today's AI refinement: redacted problem text (≤ 500 chars), aliased names, no PIDs, hostnames, user
names or paths in anything sent. New probes return names/ids/dates only. Docs (DIAGNOSIS.md, README privacy
section) list exactly what each tool can send.

### Records and metrics

- Each agent turn is audited (`agent.turn`: model, tool names called, tokens, outcome; never the text).
- The diagnostic session records `source = "gemini_agent"`, the tool calls (name + result id + time), and the
  agent's summary. Tickets include "Investigated by Gemini agent: tools used …" in the facts section.
- Productivity metrics are unchanged; "Steps taken" keeps counting user interactions (not tool calls).

## Phase 2 design: background agent on a red alert

- **Opt-in (decided by the user):** a new Settings switch, **off by default**: "Let the Gemini agent investigate
  red alerts in the background (sends redacted measurements to Google)", stored like the other settings
  (`UNSTUCK_BACKGROUND_AGENT`, default false). Off → today's behaviour: no background cloud call; Gemini wording is
  added only when the chat opens. Documented in the README privacy section and DIAGNOSIS.md.
- In `prepared_alert.prepare`, when the switch is on, the agent is available and the daily budget allows, run the agent with a
  system-written problem ("The laptop has been in the red for a few seconds: <RedProblem.message>") in
  **non-interactive** mode: `ask_user` is not offered; limits 6 tool calls / 30 s.
- The agent is held to the red kind: its category must match it (CPU → high CPU, memory → high memory, disk →
  low disk), otherwise the rules-prepared card is used.
- Its accepted `finish` + `propose_fix` become the prepared diagnosis and dry-run card; the chat opens with the
  agent's summary and step list already there.
- On any failure: today's rules-prepared card. One background investigation per red episode (existing
  `_prepared`/`_preparing` logic).

## Testing

- Fake Gemini client that replays scripted function-call sequences (no network in tests).
- Validator: rejected fix when rules didn't find the category; invented process; unsupported number; certainty
  words; wrong script; corrective retry then fallback.
- Limits: tool-call cap, model-call cap, timeout (injected clock), daily budget reached → rules.
- Each tool returns correct, aliased, bounded data from fake stores; new probes tolerate failures (empty result).
- UI: step list appears and completes; `ask_user` continues on the next message; fallback note; voice path speaks
  the summary.
- Phase 2: prepared card from agent; fallback to rules-prepared.

## Calls made by Claude (please check)

- Manual tool loop; tools and limits as listed (8 tools calls, 6 model calls, 45 s; daily 300 000 tokens).
- Fixes only for categories the rules found; agent's own discoveries (e.g. many startup apps, a recent update)
  appear as findings and limitations, and can lead to a ticket, not a new action.
- Three new probes: startup apps, recent updates, uptime. Event logs left out (privacy, noise).
- No Gemma/Ollama agent; no Gemini Live tool calling in this work.
- Agent model defaults to the configured Gemini model.
- A pending agent question takes the next message as its answer (small-talk and fix-request filters skipped).
- Rules re-run on each continued turn; the latest result is the guardrail.
- The agent may pick any rule-found category and any process meeting the rule's own threshold; if it proposes no
  fix, the rules' recommendation for that category is used.
- The agent's validated wording replaces the rule wording on the card; tool results are never shown raw.
- No second Gemini call (`refine`) after an agent fallback; local Ollama wording still allowed.
- Phase 2 is held to the red kind.
