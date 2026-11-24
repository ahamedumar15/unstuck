"""Live system monitoring (Phase 2).

backend.py         SystemBackend interface + raw data types
psutil_backend.py  live backend (psutil + sockets)
process_worker.py  process enumeration in a helper process (keeps the UI responsive)
cpu/memory/disk/processes/network.py  collectors: rates, normalisation, growth, connectivity
store.py           thread-safe latest values + short histories
service.py         background threads at per-metric intervals
evidence.py        standard EvidenceSnapshot for diagnoses
manager.py         live ↔ simulated switching for demo mode

See docs/MONITORING.md.
"""
