# Diagnostic engine

```text
user text ──► intent ──► evidence (≥10 s of monitoring) ──► 4 rules ──► diagnosis ──► safe action
                                                                │
                                         optional AI explanation (validated), Gemini → Ollama
```

The rule-based diagnosis is shown immediately and works fully offline. AI refinement runs
afterwards in the background. If it fails or is rejected, the rule-based diagnosis stays.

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
| Gemini (`google-genai`, free-tier key in `GEMINI_API_KEY`) | Cloud | Redacted description; English facts with process names replaced by "application A/B…" unless you allow sharing them; candidate categories and allowed actions |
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
`diagnosis.refined`, and the `action.*` events described in ACTIONS.md.
