# Unstuck

**An AI IT teammate that lives on your Windows laptop.**

Describe a laptop problem in English, Sinhala or Tamil. Unstuck collects real local
performance data, explains the likely contributing factors (separating observed evidence
from assumptions), proposes one safe fix, and runs it only after you approve. It then
measures whether things improved. If they didn't, it drafts an evidence-backed IT ticket.

Everything runs locally. AI is optional: a free Gemini key or a local Ollama/Gemma model
can be added, and a rule-based engine always works offline.

> **Status: Phase 0 (foundation).** The app starts, initialises its database and shows a
> live system-readiness report. Monitoring, diagnosis, fixes and tickets arrive in the
> following phases.

## Requirements

- Windows 10 or 11
- Python 3.11 or newer (developed on 3.14)
- No paid services

## Setup

From the project root in PowerShell:

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install --upgrade pip
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
Copy-Item .env.example .env      # optional; edit to add keys
```

Or run everything in one step: `powershell -ExecutionPolicy Bypass -File scripts\setup.ps1`

## Run

```powershell
.\.venv\Scripts\python.exe run.py            # desktop app
.\.venv\Scripts\python.exe run.py --check    # headless health check (exit 0 = healthy)
.\.venv\Scripts\python.exe -m pytest         # tests
```

## Configuration

All settings are environment variables. They can also go in `.env`, but real environment
variables take precedence. See [.env.example](.env.example).

| Variable | Default | Purpose |
|---|---|---|
| `GEMINI_API_KEY` | *(empty)* | Optional free-tier Gemini key |
| `GEMINI_MODEL` | `gemini-2.5-flash` | Gemini model name |
| `OLLAMA_ENABLED` | `false` | Use a local Ollama server |
| `OLLAMA_URL` | `http://localhost:11434` | Ollama endpoint |
| `OLLAMA_MODEL` | `gemma3:4b` | Local model name |
| `UNSTUCK_DATA_DIR` | `data/` | Database and logs location |
| `UNSTUCK_DB_PATH` | `<data>/unstuck.db` | SQLite file |
| `UNSTUCK_LOG_DIR` | `<data>/logs` | JSON-lines log files |
| `UNSTUCK_LOG_LEVEL` | `INFO` | Log verbosity |
| `UNSTUCK_LANGUAGE` | `en` | `en`, `si` or `ta` |
| `UNSTUCK_DEMO_MODE` | `false` | Demo mode |
| `UNSTUCK_OFFLINE_MODE` | `false` | Never contact any AI service |

## Privacy and safety

- Unstuck never collects keystrokes, screenshots, browsing history, window titles or personal files.
- No action runs without explicit approval. Actions come from a fixed allow-list, never from AI-generated commands.
- Every action is written to an append-only audit log that the database itself enforces.
- API keys are read from the environment only and are redacted from logs.
- Local data (database, logs) stays in `data/`, which is git-ignored.

## Project layout

See [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) for the layer map, startup sequence and
migration rules, and [docs/DEPENDENCIES.md](docs/DEPENDENCIES.md) for pinned versions.
