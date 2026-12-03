# Monitoring

Unstuck measures this laptop locally with `psutil` and the standard `socket` library.
Raw readings stay in memory on the device. Nothing is uploaded.

## What is collected

| Area | Values | Interval |
| --- | --- | --- |
| CPU | usage %, logical/physical cores, frequency (when Windows reports it), 10-min history | 1 s |
| Memory | total, available, used, utilisation %, 10-min history | 1 s |
| Processes | PID, name, CPU % (share of the whole machine), memory, memory %, status, memory-growth tracking | 2 s |
| Disk | total/used/free per drive, utilisation %, read/write throughput | 5 s |
| Network | adapter state, link speed, throughput, errors/drops, connectivity verdict, latency, failed connection attempts | 10 s |

**Never collected:** executable paths, usernames, open files, environment variables, window
titles, keystrokes, screenshots or browsing history. Tests enforce this: the mocked
`psutil.Process` fails the test if any other attribute is accessed.

**One narrow exception: script names.** A script shows up only as its interpreter
("python.exe", "node.exe"…), which can't pinpoint a problem. So for the displayed processes
whose name is a known interpreter (python/pythonw/py, node/deno/bun, java/javaw,
powershell/pwsh, wscript/cscript, ruby, perl, php, Rscript, cmd), the command line is read
**only to keep the script's file name**, and everything else is discarded: "python.exe
(leaky.py)" or "python.exe (-m http.server)". No folders, no arguments, and nothing for
inline code (`-c`, `-EncodedCommand`). Other processes' command lines are never read. The name
stays on this laptop; cloud AI sees the whole label as "application A" unless you allow sharing
process names. See `app/monitoring/scripts.py`.

## Architecture

```text
SystemBackend ──► collectors ──► MonitorStore ◄── UI (QTimer, 1 s, read-only)
 (psutil or       (rates,          (thread-safe,      └─ EvidenceSnapshot
  simulator)       growth,          latest + history)
                   connectivity)
        ▲
 MonitoringService: one daemon thread per task (cpu_memory, processes, disk, network)
```

- **No blocking work on the UI thread.** The UI reads the store once a second and builds
  nothing expensive. Each collection task runs on its own thread, so a slow network check
  never delays CPU sampling.
- **Process enumeration runs in a helper process** (`process_worker.py`). On Windows,
  psutil reads protected processes with a call that snapshots the whole process table
  (~4 ms) while holding Python's GIL. With ~250 processes this starved the UI thread:
  the measured worst UI stall was **~1 s** in-thread versus **~110 ms** with the helper.
  The helper is started with `spawn`, answers over a pipe, is restarted automatically if
  it dies, and has a 15 s timeout. Reads use `Process.oneshot()`, which halved sampling
  cost (≈1.15 s → ≈0.55 s).
- **Failures are visible, not fatal.** An exception in a task is recorded in the store as
  a `CollectionError`, shown on Device Health, and cleared when the task recovers. Drives
  that are not ready or deny access are listed too. Protected processes Windows won't let
  us read fully are counted (`restricted_process_count`).

## Memory-growth detection

A process is reported as having *potentially growing* memory only if, within the last 10
minutes:

- it was observed for at least **60 s** and **10 samples**;
- it grew by at least **50 MB** and **10 %** of its starting size;
- its least-squares growth rate is at least **5 MB/min**;
- at least **70 %** of sample-to-sample steps did not shrink.

History is keyed by *(PID, name)*, so a reused PID never merges two programs. Findings are
always phrased as observed growth, never as a proven leak.

Unstuck's own processes (the app, the launcher that started it and its process-sampler helper) are not
tracked: the app's memory rises steadily while it starts up, and that is not a problem with another program.
They still appear in the process lists, so the numbers add up.

## Network verdicts

The check opens and closes TCP connections (no data sent) to the test endpoint, by default
`www.msftconnecttest.com:80`, which Windows itself already uses. Four attempts are made.
"Failed connection attempts" is the share of those that failed. It is **not** ICMP packet
loss, which many networks block.

| Verdict | Meaning |
| --- | --- |
| Online | Endpoint answered; median latency < 300 ms and < 50 % failed attempts (one failure in four is normal noise) |
| Unstable (degraded) | Endpoint answered, but slowly (≥ 300 ms) or with ≥ 50 % failed attempts |
| Online (endpoint unreachable) | Endpoint failed, but a reference address (1.1.1.1 or 8.8.8.8, by IP) answered: **the internet works**, the test endpoint doesn't |
| DNS problem | Endpoint name couldn't be resolved, but a reference address answered |
| No internet | An adapter is connected, but nothing answered |
| Disconnected | No physical adapter is connected. Virtual adapters (Hyper-V, WSL, VPN) report "up" even with Wi-Fi off, so they don't count |
| Checks off | Disabled in Settings. No probes are sent |

The endpoint, port and on/off switch are in **Settings → Network checks**. The reference
addresses are contacted only when the endpoint fails.

## Evidence snapshot

`AppContext.evidence()` returns an `EvidenceSnapshot` summarising the last 30 s:
timestamp, sampling start and duration, sample count, CPU average and maximum, CPU and
memory readings, disks and I/O, the network report, top CPU and memory processes,
memory-growth findings, restricted-process count, collection errors, and whether the data
was simulated (plus which scenarios). The diagnosis engine (next phase) builds on it.

## Demo simulation

In demo mode the live backend is swapped for `SimulatedBackend`. It implements the same
interface, so simulated values flow through the **same** collectors, charts and growth
detector. Scenarios are started and stopped on **Device Health → Simulation scenarios**:

| Scenario | Effect |
| --- | --- |
| Growing memory | `DemoLeak.exe` gains ~8 MB/s; detected after ~1 min |
| High CPU | `DemoCpuHog.exe`, CPU > 90 % |
| Low disk space | Drive C: ~99 % full (6 GB free) |
| Network instability | ~420 ms latency and ~40 % of connection attempts fail |

All simulated values carry a **DEMO DATA** badge. Simulated process names start with
"Demo", every snapshot lists the active scenarios, and scenario changes are audited
(`demo.scenario_started` / `demo.scenario_stopped`). Each demo session starts with all
scenarios off.
