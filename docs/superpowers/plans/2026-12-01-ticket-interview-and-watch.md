# IT ticket interview + keep watching: Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Turn "Prepare IT ticket" into a 4-question interview inside the offer card, and keep watching open tickets: log recurrences and offer a measured "IT says it's fixed – check now" re-check that can close a ticket as verified fixed.

**Architecture:** Interview answers are stored as catalog keys in `TicketFacts.user_report` and rendered in English. A per-ticket reference `MetricWindow` (captured when the interview opens) plus a new `ticket_events` table back the recurrence log and re-checks. A new `app/tickets/watch.py` holds the pure watch rules; `TicketService` orchestrates; `VerificationService` gains a non-action window capture and a re-check observation; the shell feeds red episodes to the service.

**Tech Stack:** Python 3.11+, PySide6, SQLite (migrations in `app/database/db.py`), pydantic v2, pytest + pytest-qt.

**Spec:** [docs/superpowers/specs/2026-12-01-ticket-interview-and-watch-design.md](../specs/2026-12-01-ticket-interview-and-watch-design.md)

## Global Constraints

- **Git is read-only for the implementer.** Never `git add/commit/branch`. Every task ends with "leave changes unstaged"; the user commits. Suggested branch: `feature/ticket-interview-and-watch`.
- Tickets remain local drafts. No helpdesk/network calls; `"submitted_to_helpdesk": false` and `render.NOT_SUBMITTED` unchanged.
- All new user-facing chat/offer strings are catalog keys in `app/i18n/voice_catalog.py` with `en`, `si`, `ta`. Ticket bodies stay English.
- Interview answers never change `TicketFacts.severity`.
- Questions/answers exactly: `started` {`just_now`,`earlier_today`,`this_week`,`longer_ago`}; `impact` {`cannot_work`,`slowing_down`,`annoying`}; `recurring` {`first_time`,`keeps_coming_back`}; `changed` {`update`,`new_app`,`network_or_place`,`nothing_known`}.
- Watch limits: watched = status in {`draft`,`sent_by_user`} AND age ≤ 14 days AND has a stored `reference` (stored for every new ticket whose category has a focus; its `window` may be None). Re-check additionally needs `reference.window`. Recurrences only for focus cpu/memory/disk. ≤ 20 recurrence events per ticket; markdown shows latest 5.
- `closed_verified` only when re-check verdict is Improved AND the now-window is below the diagnosis trigger AND no recurrence was logged during the re-check.
- Pre-existing tickets: `triage_version` 1 (9 questions), never watched.
- Run tests with `.\.venv\Scripts\python.exe -m pytest`.

## Review Focus

1. **App closes mid re-check** → `VerificationCancelled` must leave the ticket unchanged with no event (Task 5 test `test_recheck_cancelled_records_nothing`).
2. **User closes the chat / starts a new conversation while the stepper is open** → offer still counts as in flight; no ticket is created silently (Task 6 test `test_open_interview_keeps_conversation`).
3. **Same red episode while two tickets of the same focus are open** → each watched ticket gets exactly one event; a closed or 15-day-old ticket gets none (Task 5 test `test_recurrence_only_hits_watched_matching_tickets`).
4. **Re-check pressed twice quickly** → second press is ignored while one is running (Task 7 test `test_recheck_button_disabled_while_running`).
5. **Sinhala/Tamil interview** → chips show translated text but the ticket shows English labels (Task 1 test `test_user_report_renders_english_for_si_ta`).

---

### Task 1: Interview questions, facts and rendering

**Files:**
- Create: `app/tickets/interview.py`
- Modify: `app/tickets/models.py` (TicketFacts), `app/tickets/content.py:84-100`, `app/tickets/render.py` (`markdown`, `completeness`, `export_json`), `app/i18n/voice_catalog.py` (ticket offer section)
- Test: `tests/test_ticket_interview.py`

**Interfaces:**
- Produces:
  - `interview.QUESTIONS: tuple[Question, ...]`, `@dataclass(frozen=True) Question(key: str, answers: tuple[str, ...])`, in the order started, impact, recurring, changed.
  - `interview.question_text(key: str, lang: str) -> str` (catalog `ticket.q.<key>`), `interview.answer_text(key: str, answer: str, lang: str) -> str` (catalog `ticket.a.<key>.<answer>`), `interview.validate(report: dict[str, str]) -> dict[str, str]` (drops unknown keys/answers).
  - `TicketFacts.user_report: dict[str, str] = {}`, `TicketFacts.triage_version: int = 1`.
  - `content.triage_answers(facts) -> list[tuple[str, bool]]` uses 9 questions when `triage_version == 1`, 13 when `2` (the 4 new ones are "When did it start, per the user?", "How much is it affecting work?", "Has it happened before?", "Did anything change just before?", answered when the key is in `user_report`).
  - `render.markdown` adds `## Reported by the user` after "User's description" when `user_report` is non-empty: one bullet per answer, `- **<English question>:** <English answer>`; impact labelled "User-reported impact". Then `_Reported by the user in the interview; not measured._`
  - Catalog keys: `ticket.q.*`, `ticket.a.*.*`, `ticket.interview.progress` ("Question {n} of {total}"), `ticket.interview.skip` ("Skip"), `ticket.interview.skip_all` ("Skip questions"), `ticket.interview.meter` ("IT-ready: {n} of {total}"), `ticket.offer.watching` ("Unstuck will keep watching for this problem.").

- [ ] **Step 1: Write failing tests** in `tests/test_ticket_interview.py`:
  - `test_questions_and_answers_are_exactly_the_spec`: keys and answer tuples equal the Global Constraints lists.
  - `test_every_question_and_answer_has_en_si_ta_text`: for each lang, `question_text`/`answer_text` non-empty and differ from the key.
  - `test_validate_drops_unknown`: `validate({"impact": "cannot_work", "impact2": "x", "started": "bogus"}) == {"impact": "cannot_work"}`.
  - `test_user_report_section_and_triage_13`: build `TicketFacts` (minimal fields, `triage_version=2`, `user_report={"impact": "cannot_work", "started": "this_week"}`); markdown contains `## Reported by the user`, `**User-reported impact:** I can't work`; `completeness(facts)["triage_total"] == 13`, answered counts include 2 user questions.
  - `test_impact_never_changes_severity`: same facts with `severity="medium"` and `impact=cannot_work` → `facts.severity == "medium"` and markdown `| Severity | Medium |`.
  - `test_version_1_keeps_nine_questions`: facts with default `triage_version` → `triage_total == 9`, no `## Reported by the user`.
  - `test_user_report_renders_english_for_si_ta`: `language="si"`, report `{"recurring": "keeps_coming_back"}` → markdown contains "It keeps coming back".
- [ ] **Step 2:** Run `.\.venv\Scripts\python.exe -m pytest tests/test_ticket_interview.py -v` → FAIL (import error).
- [ ] **Step 3:** Implement the interfaces above. `export_json` includes `user_report` and `triage_version` (already via facts dump; assert nothing strips them).
- [ ] **Step 4:** Run the new tests plus `tests/test_tickets.py` → PASS (existing tickets stay 9 questions).
- [ ] **Step 5:** Leave changes unstaged.

### Task 2: Ticket creation with answers + meter preview

**Files:**
- Modify: `app/tickets/service.py` (`create_for_session`, `create_from_screen`), `app/tickets/facts.py` (`_finish`)
- Test: `tests/test_ticket_interview.py`

**Interfaces:**
- Consumes: Task 1.
- Produces:
  - `TicketService.create_for_session(session_id: str, *, user_report: dict[str, str] | None = None, reference: dict | None = None) -> Ticket` (`reference` is a `TicketReference.model_dump(mode="json")` from Task 5)
  - `TicketService.create_from_screen(problem, diagnosis, flows, session_started_at=None, *, user_report=None, reference=None) -> Ticket`
  - `TicketService.triage_preview(*, session_id: str | None, problem: str, diagnosis, flows: list[FlowRecord], started_at: datetime | None) -> tuple[int, int]` → (answered, 13) for the measured part, building facts with ticket id `"PREVIEW"` and saving nothing.
  - New tickets are created with `triage_version=2` and `interview.validate(user_report)`. (`reference` is accepted here but stored in Task 5; until then ignore it.)

- [ ] **Step 1: Write failing tests**: `test_ticket_created_with_answers_counts_them` (use `_diagnose` + `_fix_and_verify` helpers from `tests/test_tickets.py`, import them; ticket from `create_for_session(sid, user_report={"impact": "slowing_down"})` → `triage_total == 13`, `triage_answered == preview_answered + 1`, audit `ticket.created` details still `submitted False`); `test_triage_preview_saves_nothing` (count of `tickets` rows unchanged).
- [ ] **Step 2:** Run → FAIL.
- [ ] **Step 3:** Implement. `audit` details gain `"user_report_keys": sorted(report)` (keys only).
- [ ] **Step 4:** Run `tests/test_ticket_interview.py tests/test_tickets.py` → PASS.
- [ ] **Step 5:** Leave changes unstaged.

### Task 3: Storage: migration 5, status, events, reference

**Files:**
- Modify: `app/database/db.py` (MIGRATIONS, EXPECTED_TABLES), `app/database/repositories.py` (TicketRepository), `app/core/models.py` (TicketStatus, Ticket)
- Test: `tests/test_repositories.py`, `tests/test_database.py`

**Interfaces:**
- Produces:
  - Migration `version=5`, description "ticket watching: reference window and events": `ALTER TABLE tickets ADD COLUMN reference_json TEXT;` `CREATE TABLE ticket_events (id INTEGER PRIMARY KEY AUTOINCREMENT, ticket_id TEXT NOT NULL, occurred_at TEXT NOT NULL, kind TEXT NOT NULL CHECK (kind IN ('recurrence','recheck')), details_json TEXT NOT NULL); CREATE INDEX idx_ticket_events_ticket ON ticket_events (ticket_id, occurred_at);` and `"ticket_events"` in EXPECTED_TABLES.
  - `TicketStatus.CLOSED_VERIFIED = "closed_verified"`.
  - `Ticket.reference: dict[str, Any] | None = None`, `Ticket.events: list[dict[str, Any]] = []` (each `{"occurred_at": iso str, "kind": str, "details": dict}`).
  - `TicketRepository.set_reference(ticket_id: str, reference: dict) -> None`, `add_event(ticket_id: str, kind: str, occurred_at: datetime, details: dict) -> None`, `events(ticket_id: str) -> list[dict]` (oldest first), `count_events(ticket_id: str, kind: str) -> int`. `get`/`list_recent` fill `reference` and `events`. `add` writes `reference_json`.

- [ ] **Step 1: Write failing tests**: `test_migration_5_adds_ticket_events` (fresh DB at latest version has the table and column; a DB migrated from v4 does too); `test_ticket_reference_and_events_roundtrip`; `test_closed_verified_status_roundtrips`.
- [ ] **Step 2:** Run `tests/test_repositories.py tests/test_database.py -v` → FAIL.
- [ ] **Step 3:** Implement.
- [ ] **Step 4:** Run full `tests/` → PASS.
- [ ] **Step 5:** Leave changes unstaged.

### Task 4: Verification: window capture, re-check observation, evidence helpers

**Files:**
- Modify: `app/verification/compare.py`, `app/verification/service.py`
- Test: `tests/test_verification.py`

**Interfaces:**
- Produces:
  - `compare.shows_problem(window: MetricWindow, focus: Focus) -> bool`: CPU mean ≥ `CPU_RELEVANT_AVG`; memory mean ≥ `MEM_RELEVANT_PCT`; disk last free reading `< DISK_TRIGGER_FREE_GB` or `< DISK_TRIGGER_FREE_PCT` % of `disk_total_gb`; network: `network_checks_enabled` and any sample `state != "online"`. Also requires `MIN_SAMPLES[focus][0]` primary samples.
  - `compare.still_present(window: MetricWindow, focus: Focus) -> bool`: CPU mean ≥ `CPU_STILL_HIGH`; memory mean ≥ `MEM_STILL_HIGH`; disk same rule as `shows_problem`; network any non-online sample.
  - `judge(...)` with `ctx.execution_status == "recheck"` appends neither `note.executed_not_proof` nor `note.execution_incomplete`.
  - `VerificationService.capture_window(focus: Focus, since: datetime, until: datetime, *, disk_mount: str | None, simulated: bool, phase: str = "reference") -> MetricWindow | None` (None when no source). Refactor `_window` so its mount and `simulated` come from parameters; `capture_before`/`observe` pass `_disk_mount(preview, …)` and `preview.simulated` (behaviour unchanged).
  - `VerificationService.observe_recheck(reference: MetricWindow, focus: Focus, *, lang: str = "en", on_event: Callable[[TimelineEvent], None] = lambda e: None) -> RecheckResult`, blocking; window `cfg.window_s` with `settle_s = 0`, same extension rule as `observe`, raises `VerificationCancelled`. No early stop.
  - `@dataclass(frozen=True) RecheckResult(verdict: VerificationVerdict, still_present: bool, explanation: str, reasons: list[str], comparisons: list[MetricComparison], started_at: datetime, finished_at: datetime)` in `app/verification/models.py`; explanation/comparisons in `lang`.

- [ ] **Step 1: Write failing tests** (use the existing `window(...)` helper in `tests/test_verification.py`): `test_shows_problem_thresholds` (CPU 49 → False, 60 → True; memory 74/80; disk below/above trigger; network all-online → False); `test_still_present_uses_trigger`; `test_recheck_context_adds_no_execution_note`; `test_observe_recheck_improved_and_still_present` (fake source: reference CPU 95, now 30 → IMPROVED, still_present False; now 80 → IMPROVED or UNRESOLVED with still_present per `CPU_STILL_HIGH`); `test_capture_before_unchanged_after_refactor` (existing tests stay green).
- [ ] **Step 2:** Run `tests/test_verification.py -v` → FAIL.
- [ ] **Step 3:** Implement.
- [ ] **Step 4:** Run full `tests/` → PASS.
- [ ] **Step 5:** Leave changes unstaged.

### Task 5: Watch rules and service (reference, recurrences, re-check, rendering)

**Files:**
- Create: `app/tickets/watch.py`
- Modify: `app/tickets/service.py`, `app/tickets/render.py`, `app/core/orchestrator.py` (pass the verification service to `TicketService`)
- Test: `tests/test_ticket_watch.py`

**Interfaces:**
- Consumes: Tasks 2–4.
- Produces (`watch.py`, pure):
  - `WATCH_DAYS = 14`, `MAX_RECURRENCES = 20`, `SHOWN_RECURRENCES = 5`, `RECENT_RECURRENCE_H = 24`.
  - `focus_for_category(category: str | None) -> Focus | None`: high_cpu→CPU, high_memory→MEMORY, low_disk→DISK, network→NETWORK, else None.
  - `RED_FOCUS: dict[RedKind, Focus]` = cpu→CPU, memory→MEMORY, disk→DISK.
  - `class TicketReference(BaseModel)`: `focus: Focus`, `disk_mount: str | None`, `window: MetricWindow | None`, `source: Literal["fix_after", "diagnosis", "none"]`. `window is None` (source `"none"`) means no usable measurements: recurrences still logged, re-check impossible.
  - `is_watched(ticket: Ticket, now: datetime) -> bool`: status in {draft, sent_by_user}, `now - created_at <= 14 days`, `ticket.reference is not None` (so pre-feature tickets are never watched).
  - `can_recheck(ticket: Ticket, now: datetime) -> bool`: `is_watched` and `reference["window"] is not None`.
  - `recurrence_matches(ticket: Ticket, kind: RedKind, mount: str | None) -> bool`: reference focus == `RED_FOCUS[kind]`, and for disk `mount` equals the stored `disk_mount` (case-insensitive, trailing `\` ignored).
  - `recheck_outcome(result: RecheckResult, recurred_during: bool) -> tuple[str, str | None]` → (`"verified_fixed" | "better_still_high" | "still_happening" | "couldnt_tell"`, new status or None): Improved ∧ ¬still_present ∧ ¬recurred_during → (`verified_fixed`, `closed_verified`); Improved otherwise → `better_still_high`; Unresolved → `still_happening`; Inconclusive → `couldnt_tell`.
- Produces (`TicketService`):
  - `__init__(..., verification: VerificationService | None = None)`.
  - `capture_reference(diagnosis, *, session_id: str | None) -> TicketReference | None`: focus from `diagnosis.issue_category`; None if no focus. (1) If `session_id`, read the latest `fix_history` row for that session with `after_json` whose stored verification `focus` equals the focus; use its after window. (2) Else `verification.capture_window(focus, measured_at − sampling_duration_s, measured_at, disk_mount=…, simulated=diagnosis.is_simulated)`; disk mount from the `ev.disk_free` evidence `params["mount"]`, else the fullest drive in the current snapshot. (3) If no window, or not `compare.shows_problem(window, focus)`, return `TicketReference(focus, disk_mount, window=None, source="none")`. Return None only when the category has no focus.
  - `create_*` store the `reference` dict in `Ticket.reference` and via `set_reference` (demo: in memory).
  - `note_recurrence(problem: RedProblem, mount: str | None = None) -> list[str]` (ticket ids hit): for every ticket in `list_tickets()` that `is_watched` and `recurrence_matches`, if `count_events(id, "recurrence") < 20` add event `{"message": problem.message, "kind": problem.kind}`, re-render, audit `ticket.recurrence`. Demo mode works on `demo_tickets` only.
  - `recheck(ticket: Ticket, *, on_event=...) -> Ticket` (blocking, worker thread): raises `ValueError` unless `can_recheck`; runs `observe_recheck`; `recurred_during` = a recurrence event with `occurred_at` in [started_at, finished_at]; runs it with `lang="en"` (tickets are English, so `explanation`/`comparisons` are already English); adds a `recheck` event `{"outcome", "verdict", "explanation", "comparisons", "recent_recurrences": n_last_24h}`; applies the new status if any; re-renders; audits `ticket.recheck`. On `VerificationCancelled` records nothing and re-raises.
  - `render.markdown(..., events: list[dict] = ())` adds `## Since this ticket was prepared`: "Came back N times (first …, last …)" + latest 5 messages; each re-check as `### Re-check <time>: <Outcome label>` with explanation, the intermittent warning when `recent_recurrences > 0` and outcome `verified_fixed` ("It came back {n} times in the last 24 h; one quiet window may not catch an intermittent problem."), and the before/now/difference table. `export_json` adds `events` and `reference_focus`.

- [ ] **Step 1: Write failing tests** in `tests/test_ticket_watch.py`: `test_focus_for_category`; `test_is_watched_limits` (draft ✓, sent_by_user ✓, closed ✗, closed_verified ✗, 15 days ✗, no reference ✗); `test_recurrence_only_hits_watched_matching_tickets` (CPU episode → CPU ticket gets 1 event; memory ticket, closed CPU ticket and old CPU ticket get 0; disk D: episode doesn't hit C: ticket); `test_recurrence_cap_20`; `test_recheck_outcome_mapping` (four rows from the mapping above); `test_capture_reference_refuses_window_without_problem` (CPU idle at diagnosis → reference with `window is None`, `source == "none"`; that ticket still gets recurrences but `can_recheck` is False); `test_no_focus_category_has_no_reference` (no_issue_detected → None, never watched); `test_capture_reference_prefers_same_focus_fix_after_window` (real session via `_fix_and_verify` with unresolved CPU → `source == "fix_after"`); `test_recheck_closes_verified_and_renders` (fake verification returning Improved/not still present → status `closed_verified`, markdown has `## Since this ticket was prepared`); `test_recheck_cancelled_records_nothing`; `test_demo_tickets_watched_in_memory_only`.
- [ ] **Step 2:** Run `tests/test_ticket_watch.py -v` → FAIL.
- [ ] **Step 3:** Implement. `set_status` and `improve_with_ai` must pass `events` and keep `reference` when re-rendering.
- [ ] **Step 4:** Run full `tests/` → PASS.
- [ ] **Step 5:** Leave changes unstaged.

### Task 6: Offer card stepper and assistant wiring

**Files:**
- Modify: `app/ui/components/ticket_offer.py`, `app/ui/pages/assistant_page.py:576-628`
- Test: `tests/test_ui.py`, `tests/test_compact_assistant.py`

**Interfaces:**
- Consumes: Task 1 (`interview`), Task 2 (`triage_preview`, `create_*` kwargs), Task 5 (`capture_reference`).
- Produces:
  - `TicketOffer` signals: `interview_started = Signal()`, `question_shown = Signal(str)` (spoken text), `create_clicked = Signal(dict)` (the validated user_report). Keep `view_clicked`.
  - `TicketOffer.start_interview(measured: int, total: int) -> None`; `answer(key: str, answer: str) -> None`; `skip() -> None`; `skip_all() -> None`; read-only `report: dict[str, str]`; `meter_label: QLabel` text = `ticket.interview.meter` with `n = measured + len(report)`.
  - Pressing **Prepare IT ticket** emits `interview_started`; after the last question or `skip_all`, the card disables input and emits `create_clicked(report)` exactly once. `set_created` additionally shows `ticket.offer.watching` when the ticket has a reference.
  - Chips are `button(answer_text, variant="ghost")` in a `FlowLayout`; each has accessible name = answer text.
  - `AssistantPage`: on `interview_started` → compute `triage_preview` and call `offer.start_interview(...)`; capture the reference on a worker (`run_in_background(lambda: tickets.capture_reference(diagnosis, session_id=…))`) and keep it on the turn; on `question_shown` → `self.voice.speak(text, lang)`; on `create_clicked(report)` → `_create_ticket(slot, offer, report)` passing `user_report` and the captured reference (None if not ready).

- [ ] **Step 1: Write failing tests** (extend the existing unresolved-fix UI test setup in `tests/test_ui.py:969`): `test_prepare_starts_interview_then_creates_with_answers` (click Prepare → progress "Question 1 of 4"; click chip "I can't work" on question 2 after Skip on 1; Skip all → one ticket in repo with `facts["user_report"] == {"impact": "cannot_work"}`); `test_skip_questions_creates_immediately`; `test_meter_counts_answers` (meter text goes from `N of 13` to `N+1 of 13`); `test_open_interview_keeps_conversation` (`has_work_in_flight()` True during interview); `test_question_is_spoken` (voice speak spy receives question 1 text in the chat language); compact layout test in `tests/test_compact_assistant.py` that the stepper wraps without horizontal scroll.
- [ ] **Step 2:** Run `tests/test_ui.py tests/test_compact_assistant.py -k "interview or skip or meter or question or offer" -v` → FAIL.
- [ ] **Step 3:** Implement.
- [ ] **Step 4:** Run full `tests/` → PASS.
- [ ] **Step 5:** Leave changes unstaged.

### Task 7: Shell recurrence hook and IT Tickets page

**Files:**
- Modify: `app/ui/shell.py:298-310`, `app/ui/pages/tickets_page.py`
- Test: `tests/test_shell.py`, `tests/test_ui.py`

**Interfaces:**
- Consumes: Task 5 (`note_recurrence`, `recheck`, `watch.is_watched`).
- Produces:
  - `_handle_red`: before `if self._alerts_enabled():`, `for problem in state.new: self._note_recurrence(problem)`, where `_note_recurrence` calls `ctx.tickets.note_recurrence(problem, mount)` inside try/except (log, never break the shell). Mount for disk: parse from `RedProblem.title` is fragile, so add `mount: str | None = None` to `RedProblem` and set it in `red_problems`.
  - `STATUS_LABEL` adds `"closed_verified": "Closed · verified fixed"`. List row meta adds "Watching" or "Came back N×" when watched.
  - `TicketDetail`: `watch_label` ("Watching since <date>" / reason it can't be re-checked: "Unstuck didn't record enough measurements of the problem to compare against"), `recheck_button` ("IT says it's fixed – check now", "Check again" after a re-check event); visible when `watch.can_recheck`; when watched but not re-checkable, `watch_label` shows the reason. `recheck_clicked` callback → `TicketsPage._recheck` runs `service.recheck` via `run_in_background`, disables the button and shows a countdown from `on_event` until done; notifies the outcome.

- [ ] **Step 1: Write failing tests**: `test_red_episode_logs_recurrence_with_alerts_off` (`critical_alerts_enabled=False`, a watched CPU ticket, feed snapshots past `HOLD_S` → one recurrence event); `test_recurrence_errors_never_break_shell`; `test_recheck_button_visibility` (watched+reference ✓; no reference → hidden with reason; closed → hidden); `test_recheck_button_disabled_while_running`; `test_closed_verified_label_in_list`.
- [ ] **Step 2:** Run `tests/test_shell.py tests/test_ui.py -k "recurrence or recheck or closed_verified" -v` → FAIL.
- [ ] **Step 3:** Implement.
- [ ] **Step 4:** Run full `tests/` → PASS.
- [ ] **Step 5:** Leave changes unstaged.

### Task 8: Documentation

**Files:**
- Modify: `docs/TICKETS.md` (new sections "The interview" and "Keeping watch", statuses table, triage 9→13 note), `README.md` ("IT tickets" bullet under Using the app), `docs/VERIFICATION.md` (re-check mode, `shows_problem`/`still_present`).

- [ ] **Step 1:** Update docs to match Tasks 1–7 exactly (numbers: 4 questions, 13 triage, 14 days, 20 events, 5 shown, 24 h).
- [ ] **Step 2:** Run full `tests/` once more → PASS.
- [ ] **Step 3:** Leave changes unstaged; report files changed and a suggested commit message to the user.
