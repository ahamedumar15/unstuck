# Gemini investigation agent (phase 1: chat) Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** In the chat, Gemini investigates the laptop with read-only tools, can ask one follow-up at a time, proposes one allow-listed fix, and ends in the existing diagnosis → dry-run → approve → verify → ticket flow; any failure falls back to today's rules flow.

**Architecture:** A new `app/agent/` package: `budget.py` (daily tokens), `probes.py` (3 new Windows probes), `tools.py` (tool declarations + executors over the monitor/evidence/scanners), `validate.py` (guardrails for `propose_fix`/`finish`), `prompts.py`, `loop.py` (manual google-genai function-calling loop, limits, outcomes) and `compose.py` (agent result + rules diagnosis → `Diagnosis`). `GeminiProvider` gains a tool-calling call that reuses its retry/fallback. `AssistantPage.send` routes to the agent when available and shows a live step list.

**Tech Stack:** Python 3.11+, PySide6, google-genai 3.6.1 (`types.Tool`, `types.FunctionDeclaration(parameters_json_schema=…)`, `types.ToolConfig(function_calling_config=types.FunctionCallingConfig(mode="ANY"))`, `types.AutomaticFunctionCallingConfig(disable=True)`, `types.Part.from_function_response`), pydantic v2, pytest + pytest-qt.

**Spec:** [docs/superpowers/specs/2026-12-01-gemini-agent-design.md](../specs/2026-12-01-gemini-agent-design.md)

## Global Constraints

- **Git is read-only for the implementer.** Never `git add/commit/branch/stash/checkout/reset`. Leave changes unstaged. Suggested branch: `feature/gemini-agent`.
- The agent never executes an action. Only the existing APPROVE FIX button runs one. No new action types.
- Limits per user message: ≤ 8 tool calls, ≤ 6 model calls, 45 s wall-clock from send (includes waiting for rule samples). Per conversation: ≤ 3 `ask_user` questions. Daily token budget default 300 000 (Settings), counted from `usage_metadata.total_token_count`, resets at local midnight.
- Agent available ⇔ `settings.gemini_available` and `ai_provider` ∈ {auto, gemini} and not offline and daily budget not exhausted. Otherwise today's flow, byte-for-byte.
- Nothing sent to Gemini contains PIDs, hostnames, user names or paths. Process and startup-app names are aliased via `SubjectAliaser` unless `share_process_names_with_cloud_ai`. Problem text via `redact_text`.
- Guardrails: fix only for a category the latest rules result found; process target must come from `get_top_processes` results and meet the rule's own threshold (CPU ≥ `CPU_CLOSE_PROCESS` = 25 % of total CPU; memory ≥ `MEM_CLOSE_SHARE` = 15 % of RAM, or a memory-growth finding for `end_leaking_process`), never protected; numbers in agent text must appear in tool results (±0.5); no `OVERCLAIM` words; si/ta text ≥ 70 % in script. Severity and confidence always from the rules.
- One corrective retry for a rejected `finish` or `propose_fix`; second rejection → rules recommendation for that category (fix) / rules card (finish).
- After an agent fallback: no `engine.refine` Gemini call; Ollama-only refine still allowed.
- New user-facing chat strings are catalog keys with en, si, ta.
- Tests never call the network: inject a fake genai client.
- Run tests with `./.venv/Scripts/python.exe -m pytest`. Preserve each file's line endings.

## Review Focus

1. **Gemini slow/hanging mid-demo** → reply must arrive within 45 s via fallback; the chat never spins (Task 5 `test_deadline_falls_back`, Task 7 `test_agent_timeout_shows_rules_card`).
2. **User answers "yes"/"go ahead" to an agent question** → treated as the answer, not small talk or a fix request (Task 7 `test_pending_question_takes_next_message`).
3. **Model proposes closing a process that isn't heavy, or invents a name** → rejected, corrected once, then rules recommendation (Task 4 `test_rejects_light_process`, `test_rejects_unknown_process`).
4. **Budget exhausted mid-day** → rules flow with one note, no Gemini call (Task 1 `test_budget_blocks_after_limit`, Task 7 `test_budget_exhausted_uses_rules`).
5. **Sinhala conversation** → summary in Sinhala script with English copy; step list translated (Task 4 `test_finish_script_check_si`, Task 7 `test_si_steps_and_summary`).

---

### Task 1: Settings and daily token budget

**Files:**
- Create: `app/agent/__init__.py`, `app/agent/budget.py`
- Modify: `app/config.py` (Settings fields, env parsing, `_PREFERENCE_KEYS` list near line 62), `.env.example`
- Test: `tests/test_agent_budget.py`

**Interfaces:**
- Produces:
  - `Settings.gemini_agent_model: str = ""` (env `GEMINI_AGENT_MODEL`; "" → use `gemini_model`), property `Settings.agent_model -> str`.
  - `Settings.agent_enabled: bool = True` (env `UNSTUCK_AGENT_ENABLED`), `Settings.agent_daily_token_budget: int = 300_000` (env `UNSTUCK_AGENT_DAILY_TOKENS`, 10 000–5 000 000); both saveable preferences.
  - `Settings.agent_available -> bool` per Global Constraints (excluding budget).
  - `class TokenBudget(prefs: PreferencesRepository, limit: Callable[[], int], today: Callable[[], date])`: `remaining() -> int`, `exhausted() -> bool`, `spend(tokens: int) -> None`; persisted under preference key `"agent.tokens_today"` as `{"date": "YYYY-MM-DD", "tokens": n}`; a new local date resets to 0. Thread-safe (lock).

- [ ] **Step 1:** Tests: `test_settings_defaults_and_env` (defaults; env overrides; out-of-range budget rejected like other validators); `test_agent_available_matrix` (no key / offline / provider rules / provider ollama → False; auto/gemini with key → True); `test_budget_spend_and_reset` (spend 1000 → remaining limit−1000; next day → full); `test_budget_blocks_after_limit`; `test_budget_persists_across_instances`.
- [ ] **Step 2:** Run `./.venv/Scripts/python.exe -m pytest tests/test_agent_budget.py -v` → FAIL.
- [ ] **Step 3:** Implement.
- [ ] **Step 4:** Run the new tests and `tests/test_config.py` → PASS.
- [ ] **Step 5:** Leave changes unstaged.

### Task 2: New probes (startup apps, recent updates, uptime)

**Files:**
- Create: `app/agent/probes.py`
- Test: `tests/test_agent_probes.py`

**Interfaces:**
- Produces:
  - `startup_apps(*, runner: Callable[[], list[str]] | None = None) -> list[str]`: names only (no paths/args) from `HKCU\…\Run`, `HKLM\…\Run` (via `winreg`) and the user/common Startup folders (file stem only); de-duplicated, sorted, ≤ 40; any error → `[]`.
  - `recent_updates(days: int, *, runner: Callable[[], str] | None = None) -> list[dict]`: `[{"kb": "KB5031234", "installed_on": "2026-11-28"}]` from PowerShell `Get-HotFix | Select HotFixID,InstalledOn | ConvertTo-Json` (5 s timeout, `CREATE_NO_WINDOW`), filtered to the last `days` (1–30), newest first, ≤ 20; any error → `[]`.
  - `uptime_hours(*, boot_time: Callable[[], float] = psutil.boot_time, now: Callable[[], float] = time.time) -> float` rounded to 0.1.
  - Demo mode: `simulated_probes() -> dict` with fixed values (labelled simulated) used by tools when evidence `is_simulated`.

- [ ] **Step 1:** Tests with injected runners: names stripped of paths/args and deduped; JSON parsing incl. single-object and `/Date(…)/` formats; filtering by days; failures → empty; uptime rounding.
- [ ] **Step 2:** Run → FAIL. **Step 3:** Implement. **Step 4:** Run → PASS. **Step 5:** Leave unstaged.

### Task 3: Tool declarations and executors

**Files:**
- Create: `app/agent/tools.py`
- Modify: `app/diagnosis/engine.py` (public `current_evidence() -> EvidenceSnapshot | None` wrapping `self._evidence()`, public `scan_disk(ev) -> tuple[TempScanResult | None, tuple[int, int] | None]` wrapping `_scanners`)
- Test: `tests/test_agent_tools.py`

**Interfaces:**
- Consumes: Task 2 probes; engine; `MonitorStore` (`timeline`, `network_timeline`, `top_processes`, `snapshot`).
- Produces:
  - `TOOL_NAMES` = `get_health_summary, get_metric_history, get_top_processes, get_disk_details, check_network, get_startup_apps, get_recent_updates, get_uptime, run_rules, propose_fix, ask_user, finish` (exact order).
  - `declarations(*, interactive: bool) -> list[dict]` — JSON-schema parameter specs per tool (`ask_user` omitted when not interactive); bounds: `get_metric_history(metric: "cpu"|"memory", seconds: 30–600)`, `get_top_processes(sort_by: "cpu"|"memory", limit: 1–8)`, `get_recent_updates(days: 1–30)`; `propose_fix(action_id: str, target: str (alias or ""), reason: str, evidence_ids: list[str])`; `ask_user(question: str ≤ 300)`; `finish(category, summary, factor, explanation, summary_en, factor_en, explanation_en, evidence_ids, limitations)` with category enum = IssueCategory values.
  - `@dataclass ToolResult(id: str, name: str, data: dict)`; ids `t1`, `t2`, … per turn-session.
  - `class ToolBox(engine, store_fn, aliaser: SubjectAliaser, rules: Callable[[], Diagnosis], lang: str)`: `run(name: str, args: dict) -> ToolResult` for the 9 read-only tools (bad/out-of-range args clamped; unknown name → `{"error": …}`); `results: list[ToolResult]`; `process_index: dict[str, ProcessInfo]` (alias → process seen via `get_top_processes`); `all_numbers() -> set[float]` (numbers in all result JSON). `run_rules` returns `{categories_found, main_category, factor_en, recommended_action, confidence}` from the rules diagnosis (English rendering when lang ≠ en). Values rounded (1 decimal); no PIDs, paths, hostnames in `data`.
  - `step_key(name: str) -> str` catalog key for the step list (`agent.step.<name>`); add en/si/ta strings for all 9 read-only tools plus `agent.step.propose_fix`, `agent.thinking` ("Investigating…"), `agent.fallback` ("The Gemini agent couldn't finish ({reason}); showing the rule-based diagnosis."), `agent.budget` ("Today's Gemini agent budget is used up; using the built-in rules until tomorrow.") in `app/i18n/voice_catalog.py`.

- [ ] **Step 1:** Tests with a fake engine/store: each tool's shape and rounding; aliasing on/off; no `pid`/path keys anywhere (`test_no_identifiers_in_results` scans all results); clamped args; `process_index` filled; `all_numbers`; declarations valid JSON schema and `ask_user` absent when not interactive; catalog keys exist in en/si/ta.
- [ ] **Step 2:** Run → FAIL. **Step 3:** Implement. **Step 4:** Run tests + `tests/test_diagnosis.py` → PASS. **Step 5:** Leave unstaged.

### Task 4: Guardrails

**Files:**
- Create: `app/agent/validate.py`
- Modify: `app/ai/base.py` (make `numbers_in`, `unsupported_numbers`, `script_ratio_ok` public helpers; keep old private names as aliases)
- Test: `tests/test_agent_validate.py`

**Interfaces:**
- Consumes: Task 3 `ToolBox`, `ToolResult`; `is_eligible`; rule constants; `process_safety` protected check (`app/actions/process_safety.py`).
- Produces:
  - `@dataclass FixProposal(action_id: str, params: dict, reason: str)`.
  - `check_fix(args: dict, rules: Diagnosis, box: ToolBox) -> FixProposal` raises `AgentRejection(reason: str)`. Rules: action in registry; rules found a triggered finding whose category allows it; process actions: `target` alias in `box.process_index`, real process meets threshold for that category (CPU share ≥ 25 % of total, memory ≥ 15 % of RAM, or for `end_leaking_process` a growth finding for it), not protected; params built from the real process (`pid`, `name`) and validated by `is_eligible`; non-process actions take the rule finding's own params.
  - `check_finish(args: dict, rules: Diagnosis, box: ToolBox, lang: str) -> dict` raises `AgentRejection`: category ∈ triggered categories, or ∈ {no_issue_detected, insufficient_data} when none triggered; `evidence_ids` ⊆ tool result ids and non-empty unless no issue; numbers ⊆ `box.all_numbers()` ∪ numbers in the redacted problem; no `OVERCLAIM`; when lang ∈ {si, ta} localized fields pass the script check and `*_en` fields are present; length limits as `AIAssessment`.

- [ ] **Step 1:** Tests: `test_accepts_heavy_process`, `test_rejects_light_process`, `test_rejects_unknown_process`, `test_rejects_protected`, `test_rejects_category_rules_did_not_find`, `test_non_process_fix_uses_rule_params`, `test_finish_unsupported_number`, `test_finish_overclaim`, `test_finish_script_check_si`, `test_finish_no_issue_allowed_when_nothing_found`.
- [ ] **Step 2:** Run → FAIL. **Step 3:** Implement. **Step 4:** Run + `tests/test_ai.py` → PASS. **Step 5:** Leave unstaged.

### Task 5: The agent loop

**Files:**
- Create: `app/agent/prompts.py`, `app/agent/loop.py`
- Modify: `app/ai/gemini.py` (add `GeminiProvider.generate_with_tools(contents: list, config) -> response` reusing `_call`'s retry/fallback but returning the full response; refactor `_call` to share the model loop)
- Test: `tests/test_agent_loop.py`

**Interfaces:**
- Consumes: Tasks 1, 3, 4.
- Produces:
  - `SYSTEM_PROMPT` (prompts.py): investigator role; must call tools before concluding; only claim what tools returned; no certainty words; ask at most one short question when evidence is ambiguous; reply language = user's language plus English copies; never ask for personal data.
  - `class AgentSession(lang: str, interactive: bool = True)`: `contents: list` (genai history), `questions_asked: int`, `pending_question: str | None`, `steps: list[str]` (tool names run, across turns).
  - Outcomes: `Finished(finish: dict, fix: FixProposal | None, steps: list[str], tokens: int)`, `Asked(question: str, steps, tokens)`, `Fallback(reason: str, steps, tokens)`.
  - `run_turn(session, message: str, *, provider: GeminiProvider, box: ToolBox, rules: Callable[[], Diagnosis], budget: TokenBudget, deadline: float, clock=time.monotonic, on_step: Callable[[str], None]) -> Finished | Asked | Fallback`. Config: `system_instruction=SYSTEM_PROMPT`, tools = `declarations(interactive=session.interactive and session.questions_asked < 3)`, `tool_config` mode ANY, automatic function calling disabled, temperature 0.2. Append the model's returned `Content` unchanged (keeps thought signatures) and one `Part.from_function_response` per call. Counts tokens from `usage_metadata.total_token_count` into `budget.spend` after every model call. Limits per Global Constraints; `propose_fix`/`finish` rejection → send the reason back as the function response once, then: `propose_fix` → fix = None (rules recommendation later); `finish` → `Fallback`. Any `AIProviderError` → `Fallback`. Deadline checked before each model call and tool call.
  - User message content = redacted text (`redact_text`) prefixed with `[language: <name>]`.

- [ ] **Step 1:** Tests with a scripted fake client (returns predefined function-call responses + usage): `test_happy_path_finish_with_fix`, `test_ask_user_then_continue` (second `run_turn` resumes history), `test_tool_call_cap`, `test_model_call_cap`, `test_deadline_falls_back`, `test_finish_rejected_twice_falls_back`, `test_fix_rejected_twice_finishes_without_fix`, `test_provider_error_falls_back`, `test_tokens_counted`, `test_no_ask_user_after_three_questions`, `test_history_keeps_model_content_verbatim`.
- [ ] **Step 2:** Run → FAIL. **Step 3:** Implement. **Step 4:** Run + `tests/test_ai.py` → PASS. **Step 5:** Leave unstaged.

### Task 6: Composing the diagnosis

**Files:**
- Create: `app/agent/compose.py`
- Modify: `app/diagnosis/schema.py` (`DiagnosisSource.GEMINI_AGENT = "gemini_agent"`; `Diagnosis.agent_steps: list[str] = []`, `Diagnosis.agent_summary: str | None = None`), `app/tickets/facts.py` + `app/tickets/models.py` + `app/tickets/render.py` (facts `agent_steps`; Markdown line under the diagnosis section "Investigated by the Gemini agent: <English step labels>")
- Test: `tests/test_agent_compose.py`, extend `tests/test_tickets.py`

**Interfaces:**
- Produces: `compose(rules: Diagnosis, finished: Finished, *, model_label: str, aliases: dict[str, str]) -> Diagnosis`: category from finish; severity/confidence/basis/evidence from that category's rule finding (as `_merge`); factor/explanation from finish localized fields (de-aliased); `english_text`/`english_caption` from `*_en` fields when lang ≠ en; action = accepted fix (action_id + params) else that finding's rule recommendation; `source=GEMINI_AGENT`; `agent_steps`; `agent_summary`; `ai_notes` += "Investigated by <model_label>; severity, confidence and allowed fixes come from Unstuck's rules." Pure function.

- [ ] **Step 1:** Tests: fix from agent; fallback to rule recommendation when fix None; category other than rules' main one keeps that finding's severity/confidence; de-aliasing; English text for si; ticket shows the agent line and older tickets don't.
- [ ] **Step 2:** Run → FAIL. **Step 3:** Implement. **Step 4:** Run + `tests/test_tickets.py` → PASS. **Step 5:** Leave unstaged.

### Task 7: Chat integration

**Files:**
- Create: `app/ui/components/agent_steps.py`
- Modify: `app/ui/pages/assistant_page.py` (`send`, new `_agent_turn`, `_agent_done`, `reset_conversation`, `has_work_in_flight`), `app/core/orchestrator.py` (`ctx.agent_budget`, `ctx.agent_available()`), `app/diagnosis/engine.py` (`refine` skipped when called with `cloud=False`: `refine(diagnosis, problem, *, cloud: bool = True)` — Ollama only)
- Test: `tests/test_agent_ui.py`

**Interfaces:**
- Consumes: Tasks 1–6.
- Produces:
  - `AgentSteps(QFrame)`: `add_step(text)`, `finish()`, `fail()`; a compact vertical list with a spinner on the last step.
  - `send` order: if `self.agent_session and self.agent_session.pending_question` → agent turn with this text (skip small-talk/fix filters). Else existing fix/small-talk handling. Else if `ctx.agent_available()` → agent turn. Else today's flow.
  - Agent turn: start rules `engine.diagnose(problem_so_far, lang)` on a worker immediately (problem_so_far = first message + answers); run `run_turn` on a worker with `deadline = now + 45`; `on_step` marshalled to the UI (use `run_with_progress`). On `Finished` → `compose` → `_diagnosed(problem, diagnosis, session_id=…, preview=None)` path without calling cloud refine; summary shown above the card and spoken via `self.voice.speak`. On `Asked` → assistant message with the question (spoken). On `Fallback` → the rules diagnosis via `_diagnosed` with `refine(cloud=False)`, plus a one-line `agent.fallback` note. Budget exhausted at start → `agent.budget` note + rules flow.
  - `record_diagnosis` stores the composed diagnosis (source `gemini_agent`); audit `agent.turn` {model, tools: [names], tokens, outcome} — never text.
  - New conversation clears the agent session.

- [ ] **Step 1:** Tests (fake client via monkeypatched provider factory): `test_agent_happy_path_shows_steps_summary_and_fix_card`, `test_pending_question_takes_next_message` ("yes" goes to the agent), `test_agent_timeout_shows_rules_card` (fake clock), `test_budget_exhausted_uses_rules`, `test_no_key_uses_today_flow` (existing rule tests unchanged), `test_fallback_does_not_call_cloud_refine`, `test_si_steps_and_summary`, `test_agent_turn_audited_without_text`, `test_new_conversation_clears_question`, `test_ticket_from_agent_session`.
- [ ] **Step 2:** Run → FAIL. **Step 3:** Implement. **Step 4:** Run full suite → PASS. **Step 5:** Leave unstaged.

### Task 8: Settings page and docs

**Files:**
- Modify: Settings page (find the AI section in `app/ui/pages/settings_page.py`): "Gemini agent" switch, daily token budget spinbox, "Used today: N tokens" label; `docs/DIAGNOSIS.md` (new "Gemini agent" section: flow, tools table with exactly what each can send, guardrails, limits, fallback), `README.md` (status line + Using the app + Privacy), `docs/ARCHITECTURE.md` (agent package row), `.env.example`.
- Test: `tests/test_ui.py` (settings switch persists; budget label)

- [ ] **Step 1:** Tests for the settings widgets. **Step 2:** Run → FAIL. **Step 3:** Implement + docs (numbers exactly: 8 tool calls, 6 model calls, 45 s, 3 questions, 300 000 tokens). **Step 4:** Full suite → PASS. **Step 5:** Leave unstaged; report files changed and a suggested commit message.
