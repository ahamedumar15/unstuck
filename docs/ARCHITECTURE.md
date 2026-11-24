# Unstuck architecture

## Layers

| Package | Responsibility | Phase |
|---|---|---|
| `app/config.py` | Typed settings from env / `.env`; secrets as `SecretStr` | 0 |
| `app/core` | Bootstrap (`orchestrator`), event bus, shared models, logging, errors, health checks | 0 |
| `app/database` | SQLite, versioned migrations, repositories | 0 |
| `app/ui` | PySide6 window, pages, components, theme | 0 → |
| `app/monitoring` | psutil collectors (CPU, memory, disk, processes, network) | 1 |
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
4. Create the event bus and audit repository.
5. Record `app.started` in the audit log.

The UI then runs the health checks and displays them.

## Database migrations

`app/database/db.py::MIGRATIONS` is an ordered tuple of `Migration(version, description, sql)`.

- Each pending migration runs in one transaction, together with its row in `schema_migrations`.
- Migrations are forward-only. **Never edit a released migration**: add a new version.
- A database whose version is higher than the build knows is refused.

## Safety invariants (enforced from Phase 0)

- `audit_logs` is append-only: SQLite triggers abort any UPDATE or DELETE.
- `audit_logs.actor` is constrained to `system | user | ai`.
- Configured secrets are redacted from every log record.
- Startup never calls a remote API. Gemini is verified on first use. Ollama is probed
  locally only when enabled.
- `UNSTUCK_OFFLINE_MODE=true` disables every AI provider.
