# IT ticket: interview + keep watching (design)

Date: 2026-12-01 · Status: draft for approval

## Why

Today the IT ticket flow is one button (**Prepare IT ticket**), a "Ticket UNS-… created, 9 of 12 fields" line and a
Markdown page. It reads like a draft generator: the user takes no part in it, and nothing happens to the ticket after
it is made. Two changes make it a handoff that keeps working:

1. **Interview (1A).** Before the ticket is written, Unstuck asks the few questions only a person can answer, as quick
   steps inside the offer card, with a meter that fills as the ticket becomes "IT-ready".
2. **Keep watching (4C).** While the ticket is open, Unstuck logs each time the same problem comes back, and offers
   **IT says it's fixed – check now**, a measured re-check against the numbers recorded with the ticket that closes
   it as **verified fixed** or reports **still happening**.

## Goals

- The user contributes the context IT always asks for first, in a few taps, in English, Sinhala or Tamil.
- The ticket carries evidence gathered *after* it was prepared: recurrences and re-check results.
- A ticket can be closed by measurement, not only by the user's word.

## Non-goals

- No helpdesk integration, no IT login, no server. Tickets stay local drafts (docs/TICKETS.md principles unchanged).
- No free-text interview answers in v1 (keeps the English ticket clean and avoids new redaction paths).
- No parsing of spoken answers in Voice mode; voice reads the question, the user taps a chip.
- No new Productivity metrics (a "tickets closed · verified" tile can come later).
- Recurrences are not logged for network tickets (the red alert never covers network).

## Anti-goals (a failure even if it works)

- The interview blocks or nags: every step is skippable and "Skip questions" writes the ticket at once.
- A user answer changes measured facts or the measured severity.
- A re-check claims "fixed" without the same evidence bar as fix verification.
- The recurrence log floods a ticket (one entry per red episode, capped).

## Approaches considered

- Interview: **A. steps inside the offer card with chips (chosen)** vs B. chat messages answered in free text. B felt
  more natural in voice but puts untranslated Sinhala/Tamil text in an English ticket and can't reliably fill a meter.
- Watching: A. recurrence log only; B. on-demand re-check only; **C. both (chosen)**: the log gives IT evidence while
  they work, the re-check closes the loop with a measurement.

## Part 1: Interview in the offer card

### Flow

1. The offer card appears exactly as today (same reasons, same text).
2. **Prepare IT ticket** turns the card into a stepper: "Question 1 of 4", the question, answer chips, **Skip**, and a
   small "Skip questions" link. A meter at the top shows "IT-ready: N of 13" (see Meter), rising as answers come in.
3. After the last step (answered or skipped), or on "Skip questions", the ticket is created as today
   (`create_for_session` / `create_from_screen`) with the answers passed in. The card then shows the existing
   "created" text, the **View ticket** button, and a new line: "Unstuck will keep watching for this problem."
4. One ticket per offer, as today. While the stepper is open the offer counts as unanswered in
   `has_work_in_flight()` (already true: `offer.ticket is None`).

### Questions (fixed, catalog-keyed in en/si/ta)

| Key | Question | Answers |
| --- | --- | --- |
| `started` | When did this start? | Just now · Earlier today · This week · Longer ago |
| `impact` | How much is it affecting your work? | I can't work · It's slowing me down · It's just annoying |
| `recurring` | Has this happened before? | First time · It keeps coming back |
| `changed` | Did anything change just before it started? | An update · A new app · A different network or place · Nothing I know of |

Answers are stored as keys (e.g. `{"impact": "cannot_work"}`), never as translated text, so the English ticket is
rendered from the catalog exactly like evidence is today. Skipped questions are absent.

### Voice

When the stepper opens or advances, the question is spoken with the existing `voice.speak(text, lang)` used by
`_reply`. Answers are taps only.

### Ticket content

- `TicketFacts` gains `user_report: dict[str, str]` (question key → answer key).
- `render.markdown` adds a **Reported by the user** section (English labels) after the user's description. It is
  clearly separate from measured evidence. `impact` is shown as "User-reported impact"; the measured **severity is not
  changed**.
- `TRIAGE_QUESTIONS` gains the four questions, each "answered" when present in `user_report`. Triage total becomes
  13. `TicketFacts` gains `triage_version: int = 1`; new tickets are version 2. Rendering and completeness use the
  9-question list for version 1, so re-rendering an old ticket (status change, AI summary) never turns it into
  "N of 13" with four ✗ lines. The AI summary prompt may receive the report as facts; its validator rules are
  unchanged.

### Tickets made before this feature

They have no `reference_json`, so they are **not watched**: no recurrences, no re-check. They keep the 9-question
checklist and behave exactly as today.

### Meter

"IT-ready: N of 13" = triage questions answered. Before the interview starts it shows the measured part (computed
from the session's facts); each answer adds one. Shown in the stepper and in the ticket detail's completeness line.

## Part 4: Keep watching

### What is watched

A ticket is **watched** while its status is Draft or Sent by you, it is not older than **14 days**, and it has a
**focus**: CPU, memory or disk (from the category, using the same mapping as `verification.service.focus_for` /
diagnosis categories); network has a focus for re-checks but no recurrence log. Tickets from "no issue detected" /
"not enough measurements" have no focus: no recurrences, no re-check; they can only be closed by the user.

### Reference window

The reference is captured **when the stepper opens** (not when the ticket is written, which may be minutes later after
the interview), and stored with the ticket as `reference_json` = focus + drive mount (disk only) + `MetricWindow`:
1. prefer the `after` window of the latest verified fix **of this ticket's own session**, but only if that fix was
   judged on the same focus as the ticket's category;
2. otherwise read the monitor store's history **over the diagnosis time** (`measured_at − sampling_duration_s` to
   `measured_at`; the store keeps ~10 min of CPU/memory and ~20 min of disk/network), using the same window shapes as
   `VerificationService.capture_before`.
3. **A window that doesn't show the problem is refused.** It must meet `compare`'s "relevant" thresholds (CPU average
   ≥ 50 %, memory ≥ 75 % or a large process, low disk/network failures as the judge defines them), otherwise
   `judge` would always return Inconclusive. Then the ticket has no reference and is not re-checkable.

**Drive:** for disk, the mount comes from the diagnosis's action parameters or evidence; if none, the fullest drive in
the reference snapshot. It is stored in `reference_json`.

Without a reference, the ticket still gets recurrences (when it has a focus) and the re-check button is hidden with a
one-line reason ("Unstuck didn't record enough measurements of the problem to compare against").

### Recurrence log (4A)

- `shell._handle_red` sees each red episode once (`state.new`). It calls `ctx.tickets.note_recurrence(problem)`
  **before and independent of** the `critical_alerts_enabled` check: turning alerts off stops the glow and prepared
  fix, not the ticket log. In demo mode, simulated episodes are logged against the in-memory DEMO tickets.
- The service appends one event to every watched ticket whose focus matches the `RedKind`
  (cpu→CPU, memory→MEMORY, disk→DISK **on the same drive** as the ticket's stored mount): time + the problem's plain
  message (e.g. "The CPU is at 96%. chrome.exe is using the most.").
- At most 20 recurrence events are kept per ticket; the rendered section shows the total count, first and last time,
  and the latest 5.
- Works whether or not the dashboard/chat is open (shell runs in background mode).

### Re-check (4B)

- Ticket detail gets **IT says it's fixed – check now** (label "Check again" after one re-check). Visible when the
  ticket is watched and has a reference.
- Runs on a worker thread: observe a fresh window for the focus (default 30 s, `UNSTUCK_VERIFY_WINDOW_S`), then
  `compare.judge(reference, now, Context(focus=…))`. A progress line shows the countdown.
- Outcome mapping (stricter than fix verification, because it closes the ticket):
  - **Improved, now below the diagnosis trigger** (no `note.still_high_*`), **and no recurrence logged during the
    re-check** → status becomes **Closed · verified fixed** (new `TicketStatus.CLOSED_VERIFIED`), with the
    before/now/difference table. If the ticket had recurrences in the last 24 h, the result also says "It came back
    N times recently; one quiet window may not catch an intermittent problem."
  - **Improved but still above the trigger** → event "Better, but still high", status unchanged.
  - **Unresolved** → event "Still happening", status unchanged.
  - **Inconclusive** → event "Couldn't tell", with the judge's reasons; status unchanged.
- Manual status changes stay available; "Closed" remains "closed by you (not measured)".

### Ticket content

`render.markdown` adds **Since this ticket was prepared**: recurrences (count, first/last, latest 5) and each
re-check (time, verdict, explanation, table). The body is re-rendered whenever an event is added, so Copy and .md/.json
export include it (JSON gets `events` and `reference_focus`). The AI summary is not regenerated.

### UI on the IT Tickets page

- List row: a small "Watching" or "Came back 3×" marker next to status.
- Detail: a "Watching since …" line, the re-check button, and the new sections in the Markdown body.

## Storage (migration 5)

- `ALTER TABLE tickets ADD COLUMN reference_json TEXT` (focus + `MetricWindow`).
- `CREATE TABLE ticket_events (id INTEGER PRIMARY KEY AUTOINCREMENT, ticket_id TEXT NOT NULL, occurred_at TEXT NOT
  NULL, kind TEXT NOT NULL /* recurrence | recheck */, details_json TEXT NOT NULL)`, index on `ticket_id`; add to
  `EXPECTED_TABLES`.
- `user_report` lives inside `facts_json` (no column).
- Every event is also audited (`ticket.recurrence`, `ticket.recheck`), consistent with existing ticket auditing.

## Demo mode

Demo tickets are never saved. Interview, recurrence and re-check work on `TicketService.demo_tickets` in memory for the
current session only, against the simulated source, and stay labelled DEMO.

## Testing

- Facts/render: user report section, triage 13, severity unchanged by `impact`, si/ta answers render in English.
- Service: recurrence matching per focus, cap of 20, 14-day and status cut-offs, no focus → no events.
- Re-check: verdict → status/event mapping with injected windows; missing reference message.
- Migration 5 on an existing v4 database.
- UI: stepper advance/skip/"Skip questions", meter values, one ticket per offer, re-check button visibility.
- Docs: update docs/TICKETS.md (interview, watching, statuses) and README "Using the app".

## Calls made by Claude (please check)

- The four questions and their answer chips.
- 14-day watch limit; 20-event cap; latest 5 shown.
- Reference captured when the stepper opens, over the diagnosis time (or the same-session, same-focus fix's
  after-window); refused if it doesn't show the problem.
- New status `closed_verified`, only when Improved **and** below the trigger **and** quiet during the re-check;
  "better but still high", Unresolved and Inconclusive don't change status.
- Recurrences are logged even with critical alerts off, and in demo mode for DEMO tickets; disk matches by drive.
- Pre-existing tickets aren't watched and keep 9 triage questions (`triage_version`).
- Triage total 13 for new tickets; old tickets not recomputed.
- No free-text answers and no spoken-answer parsing in v1.
