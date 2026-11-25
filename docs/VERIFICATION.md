# Verification engine and productivity timer

Unstuck never treats "the action ran" as "the problem is fixed". After every executed fix it
measures the laptop again, compares the result with measurements taken immediately before the
fix, and reaches one of three verdicts. A fix that **executed successfully can still be
UNRESOLVED or INCONCLUSIVE**.

Code: `app/verification/` (models, comparison rules, service), `app/metrics/productivity.py`,
UI in `app/ui/components/verification_panel.py` and `app/ui/action_flow.py`.

## Flow

```
APPROVE FIX ─► executor: approval valid → fresh dry run matches
                 │
                 ├─ 1. BEFORE   capture_before()          (immediately before the action)
                 ├─ 2. EXECUTE  registered action runs    (start/finish timestamps, result, audit)
                 │
UI (worker thread, never blocks the window)
                 ├─ 3. AFTER    observe(): wait ~30 s, skip a 3 s settle period
                 ├─ 4. COMPARE  compare.judge(): primary metric + context metrics
                 └─ 5. VERDICT  IMPROVED | UNRESOLVED | INCONCLUSIVE  → audit + fix history
```

Nothing is verified when nothing ran (blocked, rejected, not available). When a graceful close
did not finish (`needs_user`), verification is skipped and recorded as such; the separate forced
end, if the user approves it, is verified on its own.

## What is measured

Every measurement has its own timestamp (`Sample.at`). Windows record how many samples were
taken, over how long, and which metrics were unavailable (`SamplingQuality`).

| Window | CPU, memory | Disk free space | Network | Target process |
| --- | --- | --- | --- | --- |
| Before | last 15 s of 1 s samples (≈15 samples, so one spike can't decide) | readings of the last 15 s (every 5 s); the **last** reading is the baseline | connectivity checks of the last 60 s (every 10 s) | read 3 times: running? (same PID + name + start time), memory, CPU share |
| After | samples from 3 s to 30 s after the action (≈27) | readings in the window (≈5) | checks in the window (≈2–3) | re-read every 3 s and at the end |

If the primary metric has too few samples when the window ends, the window is extended by up
to 20 s (shown on the timeline). The window length is configurable (15–120 s) in **Settings →
Verification & productivity** or `UNSTUCK_VERIFY_WINDOW_S`.

## Which problem each fix is judged on

| Action | Focus (primary metric) | Context shown |
| --- | --- | --- |
| `close_app` for a CPU diagnosis | average system CPU % | memory %, target running, target CPU |
| `close_app` for a memory diagnosis, `end_leaking_process` | system memory % | memory used GB, target running, target memory, CPU % |
| `close_app` started from Device Health (no diagnosis) | whichever was under pressure before (memory if ≥75 % and CPU <75 %, otherwise CPU) | as above |
| `clean_temp_files`, `empty_recycle_bin` | free space on the drive the fix acted on | dry-run estimate vs measured recovery |
| `flush_dns` | share of connectivity checks that reached the internet | median latency, failed connection attempts |

## Verdict rules (`app/verification/compare.py`)

**INCONCLUSIVE** when any of these hold:

- **Too few samples.** The primary metric has fewer than the minimum samples: CPU/memory need 5 before and 10 after; disk needs 1 before and 2 after; network needs 1 check before and 2 after.
- **Too noisy.** The primary metric varied too much to separate a real change from noise. For CPU and memory this means the noise is above 15 or 6 points and no larger effect was measured. For disk it means readings after the fix moved by more than 0.5 GB and by more than the change itself.
- **The problem wasn't measurable before the fix.** This covers three cases:
  - CPU averaged under 50 %.
  - Memory was under 75 % and no single target held ≥10 % of RAM.
  - Every network check before the fix was healthy.
- **Network checks are turned off.**

**IMPROVED** when the primary metric improved by at least its minimum effect AND by more than
the noise:

| Metric | Minimum effect | Noise |
| --- | --- | --- |
| CPU | 10 points | 2 × standard error of the difference of means |
| Memory | 2 points | 2 × standard error of the difference of means |
| Disk | 0.1 GB | spread of the readings after the fix |
| Network | connectivity restored (every check after is healthy), or latency down by ≥50 ms and ≥30 %, or failed attempts down by ≥25 points | — |

**UNRESOLVED** otherwise: the issue remains or did not measurably improve (including "got worse").

The explanation always states the measured numbers. Extra notes are added when they apply:

- **Still a problem after improving.** The metric is still past the diagnosis rules' own thresholds: CPU ≥75 %, memory ≥85 %, or disk under 10 GB or 15 % free.
- **Target state.** The target process exited or is still running. If it is still running and CPU dropped anyway, the note says the drop may have another cause.
- **Executed is not proof.** "The fix ran successfully, but that alone doesn't show the problem is solved."
- **Incomplete fix.** The fix did not complete.
- **Sampling quality.** Before and after.
- **No proven cause.** It is a before/after comparison, not proof of what caused the problem.

## Storage and audit

- The audit log records `verification.completed` with the verdict, every comparison (before,
  after, delta, outcome, sample counts) and sampling quality. It also records
  `verification.skipped` when nothing could be verified.
- `fix_history` stores the verdict, `before_metrics_json`, `after_metrics_json` (full timestamped
  windows), `verification_json` (comparisons, timeline, explanation) and `verified_at`
  (migration v3). Demo-mode verifications are audited but never stored as history.
- Closing the app cancels running observations. No half-measured verdict is stored.

## Productivity timer (`app/metrics/productivity.py`)

Measured per conversation on the assistant page:

- **Start:** the user's first message.
- **End:** the moment a verification verdict is reached.
- **Interactions:** messages sent and fix-card buttons pressed (approve, reject, review again, review forced end).
- **Approved actions:** APPROVE FIX presses.

Each verified fix stores a row in `productivity_runs` (real data only), together with the manual
baseline that was set at that moment.

**Baselines are never invented.** The only baseline is the one you measure yourself, for example
by timing how long it takes to diagnose and fix a typical slowdown without Unstuck, and enter in
Settings (`UNSTUCK_BASELINE_MINUTES`, optional `UNSTUCK_BASELINE_INTERACTIONS`). Without one, the
panel says so and compares nothing. The Overview's "Minutes saved this week" is the sum of
(baseline − measured time) over this week's **IMPROVED** verifications that had a baseline. It shows
"—" otherwise, including in demo mode.
