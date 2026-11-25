"""Before/after measurement and honest verification verdicts (see docs/VERIFICATION.md).

models.py   timestamped samples, before/after windows, comparisons, timeline, result
compare.py  pure comparison rules → IMPROVED | UNRESOLVED | INCONCLUSIVE
service.py  capture before (in the executor), observe after (worker thread), record
"""
