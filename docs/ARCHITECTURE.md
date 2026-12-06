# Unstuck architecture

## Layers

| Package | Responsibility | Phase |
| --- | --- | --- |
| `app/config.py` | Typed settings from env / `.env`; secrets as `SecretStr` | 0 |
| `app/core` | Bootstrap (`orchestrator`), event bus, shared models, logging, errors, health checks | 0 |
| `app/database` | SQLite, versioned migrations, repositories | 0 |
| `app/ui` | PySide6 shell (dashboard, chat popup, floating launcher, tray), six pages, reusable components, theme, icons | 1 |
| `app/demo` | Labelled sample history, the scripted demo assistant, and the scenario simulator | 1–2 |
| `app/monitoring` | Backends, collectors, store, background service, evidence snapshots ([MONITORING.md](MONITORING.md)) | 2 |
| `app/diagnosis` | Intent, rules, documented confidence, engine ([DIAGNOSIS.md](DIAGNOSIS.md)) | 3 |
| `app/i18n` | English / Sinhala / Tamil message catalog for diagnosis text | 3 |
| `app/ai` | Gemini and Ollama providers, sanitized requests, strict output validation | 3 |
| `app/agent` | Gemini investigation agent: read-only tools with aliased results, the bounded tool-calling loop, guardrails that check its fixes and answers against the rules, the daily token budget, system prompt, and turning its conclusion into a `Diagnosis` ([DIAGNOSIS.md](DIAGNOSIS.md)); `background.py` runs it non-interactively on a red alert (opt-in) and `rules_job.py` computes the rules' guardrail diagnosis on its own thread | 8 |
| `app/actions` | Registry, process safety, platform ops, temp cleanup, dry-run previews, approvals, executor ([ACTIONS.md](ACTIONS.md)) | 3–4 |
| `app/verification` | Before/after windows, comparison rules, verdicts ([VERIFICATION.md](VERIFICATION.md)) | 5 |
| `app/tickets` | Ticket facts from recorded sessions, deterministic template, validated Gemini summary, export ([TICKETS.md](TICKETS.md)) | 7 |
| `app/metrics` | Productivity timer (5); dashboard metrics from recorded events, weekly counter, baselines (7) | 5, 7 |
| `app/voice` | Microphone (winmm), Gemini Live session for Voice mode, speaker playback, Windows voices ([VOICE.md](VOICE.md)) | 6 |

Dependencies point inward: `ui → core → database`. The core never imports Qt, so
everything except widgets is testable headlessly.

## Startup sequence (`app/core/orchestrator.py::bootstrap`)

1. Load settings (`ConfigError` on invalid values).
2. Configure logging (JSON file + console, secret redaction).
3. Open the database and apply pending migrations (`DatabaseError` on failure).
4. Create the event bus and repositories.
5. Apply saved user preferences on top of the environment settings. An invalid saved
   value is logged and ignored, so it can never stop the app from starting.
6. Record `app.started` in the audit log.
7. The GUI then calls `ctx.start_monitoring()`. The headless `--check` mode doesn't.

## Settings precedence

`defaults < environment / .env < saved preferences (Settings page)`

Only the fields in `config.USER_EDITABLE_FIELDS` can be saved as preferences.
`AppContext.update_preferences()` validates, persists, audits (`settings.changed`) and
publishes `SETTINGS_CHANGED`, and the main window then refreshes every page. The Gemini
API key is never editable in the UI: `PreferencesRepository` refuses to store it.

## UI structure (Phase 1)

- `ui/shell.py`: `AppShell` owns the dashboard, the chat popup (`ui/chat_popup.py`, holds the single
  compact `AssistantPage`), the floating launcher (`ui/launcher.py`) and the tray icon, and ends the app
  (`quit()` → `ctx.shutdown()`). While a launcher or tray exists, closing the dashboard only hides it
  (`MainWindow.hide_on_close`); with `launcher_mode = off` closing it quits. A 3 s poll (nothing publishes
  device health as an event) sets the launcher's dot and feeds `core/red_alert.py`: the dot follows
  `assess_snapshot()` at once (yellow, red, from one reading, like the Overview). A problem that **stays over
  its red limit for 3 s** (CPU >= 90%, memory >= 92% used, the system drive >= 95% full: the dot's own limits; another drive only ever makes the dot yellow) also makes
  the launcher glow (`AlertGlow`: pulsing until the chat is opened, then steady until it clears) and
  `ui/prepared_alert.py` prepares, off the UI thread, a diagnosis from the offline rules (no AI request), records
  the session and dry-runs the fix. If the user opted in to the background agent (`background_agent_enabled`, off
  by default) and the agent may run, the episode's first attempt asks `agent/background.py` first: one
  non-interactive Gemini agent investigation (6 tool calls, 4 model calls, 30 s, held to the red kind) whose card
  is recorded and dry-run the same way (on its own daemon thread, not the shared pool, with the alert's app name
  aliased unless names may be shared); any failure falls back to the rules (reusing the rules' diagnosis it already
  computed), and the retries use the rules only. Red episodes are numbered per kind: a result from an episode that
  has ended is ignored, and the agent is offered once per episode even if critical alerts are switched off and on.
  `present_prepared` then shows its finished step list and summary and does not ask Gemini again. The rules judge the last 30 s, so right after the trigger they may not see the
  problem yet: the card is retried every 3 polls while the problem lasts, up to 5 tries (about 45 s). Opening the
  chat (icon, tray, "Open chat", "Ask Unstuck") presents it through `AssistantPage.present_prepared`: Unstuck's own
  message, the diagnosis and the fix card with its dry run already done (a fresh conversation, unless one is running
  or the chat is already open, in which case the card is added below). A prepared card is dropped if the problem
  clears first and is shown only if the rules' diagnosis matches its own problem. Nothing is executed or approved
  here; approval is still the card's button. The `critical_alerts_enabled` setting turns the glow and the
  preparation off (the dot stays instant). Launcher position, popup size and
  pin state are UI state stored beside the preferences (`ui_*` keys): no audit row, no `SETTINGS_CHANGED`.
  `ui/single_instance.py` hands a second launch to the running copy over a local socket.
  `MainWindow` has no Assistant page: `navigate(PageKey.ASSISTANT)`, `ask_assistant()` and the sidebar
  "Ask Unstuck" button emit `assistant_requested`, which the shell routes to the popup.
- `core/autostart.py`: "Start with Windows" (one `HKCU\...\Run` value, written through an injectable `RunKey`
  so tests never touch the registry; `update_preferences` writes it before saving).
- `core/red_alert.py`: "has it stayed red?" (Qt-free, injectable clock). Uses the dot's own red limits from
  `core/assessment.py` (`CPU_HIGH` 90, `MEMORY_HIGH` 92, `DISK_HIGH` 95), so the dot and the alert always agree.
  A limit must stay crossed for `HOLD_S` (3 s, counted from the first poll that sees it) to count and stay clear for the same time
  to stop counting (no flicker). Network trouble and growing memory only make the dot yellow, so they never
  count. Demo data uses the same limits (its CPU and low-disk scenarios cross them; its memory leak only
  reaches about 79% used, so that scenario gives a yellow dot but no glow).
- `ui/main_window.py`: sidebar + `QStackedWidget`, fade transitions, `Ctrl+1…6`
  shortcuts, toast notifications. The sidebar collapses to icons below 1100 px.
- `ui/services.py`: `UiServices` (navigate, notify, set demo mode) is handed to every page.
- `ui/styles/theme.py` + `ui/styles/theme_manager.py`: Light and Dark palettes with the same token names.
  `PALETTE.x` reads the active palette; a component that keeps a colour re-resolves it in `apply_theme()`.
  `ThemeManager` (created in `run_gui` before any window) applies the `theme` setting (Match Windows / Light /
  Dark) on start, on `SETTINGS_CHANGED` and when Windows switches, updating every live widget in place.
  A switch takes about 2 s with every page open (target: under 2.5 s). Most of that is Qt re-applying the
  application-wide stylesheet to every widget. This was accepted because switching is rare and loses no state.
- `ui/components/`: `Card`, `StatCard`, `StateView` (loading / empty / error /
  disconnected), `Banner`, `ResponsiveGrid`, `LineChart`, `ProcessTable`, `ToggleSwitch`,
  `HealthPanel`, chat widgets (`MessageRow`, `EvidenceCard`, `FixCard`, `ThinkingIndicator`).
- `ui/workers.py`: `run_in_background()` keeps blocking work (health checks, the Ollama
  probe) off the UI thread.
- Every page implements `refresh()`, which is called when the page is shown and when
  settings change.

## Data sources and demo mode

Pages get device data through the `core.data_source.DeviceDataSource` protocol, served by
`monitoring.manager.MonitoringManager`:

| Mode | Backend | Behaviour |
| --- | --- | --- |
| Demo mode off | `PsutilBackend` | Real measurements of this laptop |
| Demo mode on | `demo.simulator.SimulatedBackend` | Simulated values through the same collectors; every value badged **DEMO DATA** |
| Monitoring not started (`--check`, tests) | `NotConnectedSource` | Returns nothing; pages show "not running" states |

Toggling demo mode swaps the backend (only one service runs). Sample *history* (activity,
fix history, tickets) in demo mode comes from `demo.data` and is never written to the
database. `TicketRepository.add` rejects demo tickets.

The main window reads the store on a 1 s `QTimer` and calls `live_update()` on the visible
page. All collection happens on background threads, and process enumeration in a helper
process. See [MONITORING.md](MONITORING.md).

## Database migrations

`app/database/db.py::MIGRATIONS` is an ordered tuple of `Migration(version, description, sql)`.

- Each pending migration runs in one transaction, together with its row in `schema_migrations`.
- Migrations are forward-only. **Never edit a released migration**: add a new version.
- A database whose version is higher than the build knows is refused.

## Safety invariants

- `audit_logs` is append-only: SQLite triggers abort any UPDATE or DELETE.
- `audit_logs.actor` is constrained to `system | user | ai`.
- Configured secrets are redacted from every log record.
- Startup never calls a remote API. Gemini is verified on first use. Ollama is probed
  locally only when enabled.
- `UNSTUCK_OFFLINE_MODE=true` disables every AI provider.
- The assistant never invents a diagnosis. Without the engine it says so; in demo mode
  approving a fix executes nothing, and the decision is audited as `fix.demo_decision`
  with `executed: false`.
- `minutes_saved` stays `None` (shown as "—") until it can be measured from verified fixes.
