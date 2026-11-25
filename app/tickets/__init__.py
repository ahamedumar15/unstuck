"""Evidence-backed IT handoff tickets (see docs/TICKETS.md).

models.py     the structured facts a ticket is generated from
facts.py      facts from a saved session (database) or the demo session on screen
content.py    deterministic labels, severity, next investigation, triage questions
render.py     deterministic Markdown / JSON (always available)
ai_writer.py  optional Gemini summary, validated so it can't add facts
service.py    create, improve, status, export (local drafts only; never submitted)
"""
