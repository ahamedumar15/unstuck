# Safe action engine

Unstuck changes the system only through a fixed registry of actions, and only after a
person has explicitly approved a dry run of that exact action and target. AI output can
*choose* among registry actions (validated, see [DIAGNOSIS.md](DIAGNOSIS.md)), but it can
never execute anything, add actions or supply commands.

```text
diagnosis / user selection
        │ action ID + parameters
        ▼
 ActionPreviewer ── dry run (changes nothing) ──► ActionCard: APPROVE FIX / REJECT FIX
        │                                                │
        │                            ApprovalManager.approve(preview)   ← button only
        ▼                                                │
 ActionExecutor.execute(approval, preview)  ◄────────────┘
   1. approval valid, unexpired (120 s), unused, bound to this preview
   2. action in the registry and executable
   3. parameters re-validated (strict models, unknown fields rejected)
   4. FRESH dry run; fingerprint must equal the approved one, and nothing may block it
   5. registered execution function (no shell, no elevation)
   6. audit log + fix history
```

## Registry (`app/actions/registry.py`)

| ID | Purpose | Risk | Reversible | Verification ([VERIFICATION.md](VERIFICATION.md)) |
| --- | --- | --- | --- | --- |
| `close_app` | Gracefully close a heavy app (user-selected on Device Health, or recommended by a diagnosis) | Medium | Yes (reopen it) | process exited, memory released, CPU reduced |
| `end_leaking_process` | Close a process with observed steady memory growth. Graceful first; a **forced** end only as a separate, explicitly approved step | Medium (graceful) / **High** (forced) | Graceful yes / forced no | process exited, memory released |
| `clean_temp_files` | Delete old files in the current user's temp folder | Low | No | free disk space increased |
| `empty_recycle_bin` | Empty the Recycle Bin after disclosing item count and size | Medium | **No** | free disk space increased |
| `flush_dns` | Clear the DNS client cache (`DnsFlushResolverCache`, user level) | Low | Yes | DNS resolves, network state |
| `create_it_ticket` | Draft an IT ticket. Preview only in this phase; drafting is the next phase | Low | Yes | — |

Each definition has a unique ID, a display name and description (translated), a risk
level, documented preconditions, a preview function, an execution function, verification
requirements and a recovery explanation. Every displayed string exists in English, Sinhala
and Tamil.

## Process safety (`process_safety.py`)

A process can be closed or ended only if **all** of the following hold. They are checked
during the preview **and again** immediately before acting:

- it is still the same process: same PID **and** name **and** start time (Windows reuses PIDs);
- its name is not on the protected list. The list covers Windows core, shell and session
  processes (`csrss`, `lsass`, `winlogon`, `svchost`, `explorer`, `dwm`, …), security and
  antivirus products (Defender, CrowdStrike, SentinelOne, Sophos, ESET, Kaspersky, McAfee,
  Norton, Bitdefender, Avast/AVG, Trend Micro, Elastic, Zscaler, …) and Unstuck itself;
- it is not a Windows service process;
- it runs under the current user's account. If the owner can't be read, it is treated as protected;
- it is not Unstuck, its launcher or any of its child processes;
- its PID is not a reserved system PID (0, 4).

**Graceful close** posts `WM_CLOSE` to the app's top-level windows, exactly like clicking
×. Multi-process apps (Chrome, Teams, VS Code) are closed through the window of their
top-level process. Unstuck then waits 15 s. If the app doesn't close (for example, it is
showing "Save changes?"), Unstuck **stops and tells you**; it never forces automatically.
For a leaking process with no window, or one that ignores the request, Unstuck offers
**"Review forced end…"**. This produces a *new* dry run (High risk, "anything unsaved WILL
be lost") that needs its own approval. Forced ends re-check identity one last time.

## Temp cleanup (`temp_cleanup.py`)

- **Roots:** only the current user's temp folder (`%TEMP%`, `%LOCALAPPDATA%\Temp`), resolved.
  A root must be a real directory named `Temp`/`Tmp`, not a link, and not near a drive root.
- **Walking:** symlinks, junctions and other reparse points are skipped and never followed,
  so nothing outside the root is reachable.
- **Files:** only regular files older than the cut-off (default 1 day) are deleted.
  Read-only files are skipped and their attributes are never changed. Files in use (locked)
  are skipped and counted.
- **Never deleted:** directories. There are no recursive deletes.
- **Re-checks before each deletion:** still a regular file, still old, still inside the root
  (resolved), still not a link.
- **Limits:** 100,000 files and 20 s per run. If the dry run hits the limit, the preview
  says "at least" and the run deletes in batches.
- **Results:** the actual counts are recorded (files deleted, bytes freed, and each skip reason).

## Recycle Bin

The preview discloses "**PERMANENTLY** delete *N* items (*X* GB)" and that it cannot be
undone. The item count and size are part of the approval fingerprint: if anything is added
to the Recycle Bin after the preview, execution is blocked and you must review it again.
Emptying uses `SHEmptyRecycleBinW` and requires no elevation.

## Approvals (`approvals.py`)

An approval is created only by `ActionExecutor.approve(preview)`, which only the
**APPROVE FIX** button calls. It is bound to the action ID, the exact target, the preview
(dry-run fingerprint) and the diagnostic session, and it carries an expiry
(`preview time + 120 s`) and the method (`ui_button`). It is single-use. Chat messages
such as "fix everything" or "yes, I approve" are ordinary diagnosis requests and never
create an approval (this is tested).

## Least privilege

All actions run with the user's own rights. Unstuck never requests administrator rights.
If Windows denies an operation, the action fails and says so, and suggests asking IT. The
action code contains no `subprocess`, `os.system`, PowerShell, `cmd.exe`, `ShellExecute`,
`runas`, `eval` or `exec` (enforced by a test that scans `app/actions`).

## Audit and history

| Event | Recorded details |
| --- | --- |
| `action.previewed` | dry-run summary: target, estimates, risk, reversibility, blocked reasons, fingerprint |
| `action.approved` / `action.approval_refused` | approval ID, target, fingerprint, expiry, method |
| `action.rejected` | dry-run summary. Nothing was executed |
| `action.executed` | approval ID and time, target, dry run, status, result details, errors, recovery instructions |
| `action.blocked` | why execution was refused (expired, changed target, failed precondition, …) |

Real (non-demo) executions and rejections are also stored in `fix_history`, including the
result details. Demo actions change only the simulator. They are audited, marked
"Simulated: nothing on this laptop was changed", and never stored as history.
