"""Safe action engine (see docs/ACTIONS.md).

registry.py        the fixed allow-list of actions and their definitions
params.py          strict parameter models (unknown fields rejected)
process_safety.py  protected-process validation (deny on any doubt)
platform.py        OS operations via psutil and Win32 APIs (no shell, no elevation)
temp_cleanup.py    contained, link-safe cleanup of the user's temp folder
handlers.py        per-action dry-run preview and execution functions
preview.py         dry runs bound to a fingerprint of the exact target
approvals.py       explicit, expiring, single-use, button-only approvals
executor.py        the only code path that changes anything; audits every outcome
"""
