# IT handoff tickets and productivity metrics

## When a ticket is offered

Unstuck offers **Prepare IT ticket** in the conversation when it couldn't solve the problem:

| Situation | Offer text |
| --- | --- |
| A fix ran, and verification says **Unresolved** | "The fix ran, but the measurements did not show improvement." |
| A fix ran, and verification says **Inconclusive** | "Unstuck couldn't confirm whether the fix helped." |
| The diagnosis has no safe automatic fix (e.g. a network problem, or no single closable app) | "There is no safe automatic fix for this." |
| **No issue measured** / **not enough measurements** | "Unstuck didn't measure a problem…" / "couldn't measure enough…" |

A ticket is only created when the user presses the button. Saying "Fix it" never creates one; it
only points to the offer. Tickets are offered in English, Sinhala and Tamil.

## What a ticket contains

A ticket is generated from the **recorded session** in SQLite (`app/tickets/facts.py`):
- `diagnostic_sessions`: the user's original words, the diagnosis, its evidence (with the
  language-independent keys and parameters) and the English rendering of the diagnosis;
- `fix_history`: each fix's approval or rejection, execution result, verification verdict, and
  the before/after comparison.

In demo mode, where sessions are never saved, the ticket is built from the labelled simulated
session on screen and is never saved either.

| Field | Source |
| --- | --- |
| Ticket ID | `UNS-YYYYMMDD-NNN` (demo: `DEMO-101`…) |
| Date and time | creation time, with time zone |
| User's description | the user's original words, unchanged (any language) |
| Issue category, severity | the diagnosis. Severity is high or medium from the diagnosis; an Unresolved fix is at least medium |
| Likely contributing factor | the diagnosis (never called a cause), its explanation and computed confidence |
| Measured evidence | every evidence fact, marked Observed or Assumption, with time and sampling duration; plus what was ruled out |
| Actions attempted / approval history | each previewed fix: approved or rejected by the user, and when |
| Execution result | status, time, message and errors |
| Verification result | verdict, explanation and the before/after/difference table |
| Limitations | the diagnosis's recorded limitations |
| Suggested next investigation | deterministic per category, prefixed with what the verdict implies (`app/tickets/content.py`) |
| Evidence completeness | fields populated out of 12; standard triage questions already answered out of 9 |

**Language.** Tickets are written in English for IT. For Sinhala/Tamil sessions:
- The evidence is re-rendered in English from its stored catalog key and parameters.
- The factor, explanation, ruled-out items, limitations and verification use the English rendering stored at diagnosis and verification time. These come from the same deterministic rules, never machine translation, so every number is identical.
- The user's own words stay in the original language, and the ticket says so.

## The optional AI ticket writer (`app/tickets/ai_writer.py`)

When Gemini is available (key set, not offline, provider Auto or Gemini), Unstuck asks it for a
3–5 sentence **summary** written from the structured facts.

- **The facts never change.** The fact sections are always the deterministic template; the AI summary sits on top, labelled "Summary written by Gemini (model) from the facts below."
- **Validated before use.** The summary is rejected, and the template summary kept, if it:
  - contains a digit that isn't in the facts;
  - spells out numbers. Seen live: Gemini wrote "twenty-three percent", which can't be checked, so the prompt now requires digits and spelled-out quantities are rejected;
  - names an `.exe` that isn't in the facts;
  - claims certainty ("root cause"…);
  - says the problem was fixed or resolved when verification wasn't Improved;
  - claims the ticket was submitted, sent or escalated.
- **Privacy.** Process names are sent as "application A" unless the user allowed sharing them, and are restored locally after validation. The user's description is redacted (emails, paths, IPs…) as for diagnosis.
- **Always available without AI.** If Gemini is unavailable, overloaded or rejected, the template ticket is complete on its own. This was verified live: both models returned 503, and the template was kept with a clear message.

## Ticket UI

The **IT Tickets** page has:
- the list (severity, status);
- the detail view;
- **Status**, which is local only: Draft · not sent / Sent by you / Closed;
- **Copy**: the full Markdown ticket to the clipboard;
- **.md** and **.json** export, where the JSON includes the structured facts and completeness and has `"submitted_to_helpdesk": false`;
- **Gemini summary**.

Every ticket says: *"Draft prepared by Unstuck on this laptop. It has not been sent to any
helpdesk."* Unstuck has no helpdesk integration and never pretends otherwise. Creating, copying,
exporting, status changes and AI summaries are all audited. File paths are not logged.

## Productivity metrics (`app/metrics/dashboard.py`, Productivity page)

All metrics are SQL over recorded events. Demo sessions are never stored, so they are never
counted. Every tile shows its method. A value that can't be measured is shown as "—", not 0 or an
estimate.

| Metric | Method |
| --- | --- |
| Issues diagnosed | saved sessions with a diagnosis |
| Fixes approved | APPROVE FIX decisions in fix history |
| Fixes verified as improved | Improved verdicts from before/after verification (out of all verified) |
| Average time to verified result | mean of measured runs: first message to verification verdict |
| Steps taken | mean interactions per verified run (messages and fix-card buttons) |
| **Estimated minutes saved** | sum over **Improved** fixes of (baseline − measured time). Only fixes that had a baseline when verified are counted; the total can be negative |
| Tickets generated | drafted tickets (local only) |
| Evidence fields populated | mean share of the 12 ticket fields with data |
| Triage questions potentially avoided | the standard questions each ticket already answers from recorded data. "Potentially": IT may still ask |
| Issues unresolved | sessions whose latest verified fix was Unresolved or Inconclusive, or that ended in a ticket without an improved fix |

**Ticket avoidance is not measured and never claimed.** There is no evidence that an employee
would otherwise have filed a ticket.

The **weekly counter** (minutes saved, improved fixes, tickets generated; Monday 00:00 local time)
is shown on the Productivity page and the Overview, and is persisted in `weekly_metrics`.

## Baselines

Baselines are times **measured by people** (stopwatch, team survey) for resolving an issue without
Unstuck. Enter them on the Productivity page: issue category or "All issues", minutes, optional
steps, number of respondents, and the **required** source. They are stored in
`baseline_measurements`; Unstuck never creates them.

The baseline used for a fix, at the moment it is verified, is chosen in this order:
1. the **respondent-weighted median** of survey entries for that issue category;
2. otherwise, the same for "All issues" entries;
3. otherwise, the personal baseline in Settings;
4. otherwise, none, and no saving is estimated.

The source text (for example "team survey median for high cpu: 15 min from 2 entries, 6
respondents") is stored with each measured run and shown next to the comparison.
