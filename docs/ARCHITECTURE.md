# Unstuck architecture

## Layers

| Package | Responsibility | Phase |
| --- | --- | --- |
| `app/config.py` | Typed settings from env / `.env`; secrets as `SecretStr` | 0 |
| `app/core` | Bootstrap (`orchestrator`), event bus, shared models, logging, errors, health checks | 0 |
| `app/database` | SQLite, versioned migrations, repositories | 0 |
| `app/ui` | PySide6 window, six pages, reusable components, theme, icons | 1 |
| `app/demo` | Clearly labelled sample data and a scripted demo assistant (demo mode only) | 1 |
| `app/monitoring` | psutil collectors (CPU, memory, disk, processes, network) | 2 |
| `app/diagnosis` | Rule engine; evidence vs. assumption separation | later |
| `app/ai` | Optional Gemini / Ollama providers behind one interface | later |
| `app/actions` | Allow-listed actions: registry, validator, preview, executor | later |
| `app/verification` | Before/after measurement, honest verdicts | later |
| `app/tickets` | Evidence-backed IT handoff tickets | later |
| `app/metrics` | Productivity metrics computed only from recorded history | later |
| `app/voice` | Optional local STT / TTS | later |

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

## Settings precedence

`defaults < environment / .env < saved preferences (Settings page)`

Only the fields in `config.USER_EDITABLE_FIELDS` can be saved as preferences.
`AppContext.update_preferences()` validates, persists, audits (`settings.changed`) and
publishes `SETTINGS_CHANGED`, and the main window then refreshes every page. The Gemini
API key is never editable in the UI: `PreferencesRepository` refuses to store it.

## UI structure (Phase 1)

- `ui/main_window.py`: sidebar + `QStackedWidget`, fade transitions, `Ctrl+1…6`
  shortcuts, toast notifications. The sidebar collapses to icons below 1100 px.
- `ui/services.py`: `UiServices` (navigate, notify, set demo mode) is handed to every page.
- `ui/components/`: `Card`, `StatCard`, `StateView` (loading / empty / error /
  disconnected), `Banner`, `ResponsiveGrid`, `LineChart`, `ProcessTable`, `ToggleSwitch`,
  `HealthPanel`, chat widgets (`MessageRow`, `EvidenceCard`, `FixCard`, `ThinkingIndicator`).
- `ui/workers.py`: `run_in_background()` keeps blocking work (health checks, the Ollama
  probe) off the UI thread.
- Every page implements `refresh()`, which is called when the page is shown and when
  settings change.

## Data sources and demo mode

Pages get device data through the `core.data_source.DeviceDataSource` protocol:

| Mode | Source | Behaviour |
| --- | --- | --- |
| Demo mode on | `demo.data.DemoDeviceSource` | Static sample data, every value badged **DEMO DATA** |
| Demo mode off, Phase 1 | `NotConnectedSource` | Returns nothing; pages show "not connected" states |
| Phase 2+ | live psutil source | Real measurements |

Demo data is never animated (so it can't pass as live) and never written to the database.
`TicketRepository.add` rejects demo tickets. Fix History, Tickets and recent activity read
the real database whenever demo mode is off.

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
