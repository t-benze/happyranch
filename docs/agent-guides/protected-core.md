# Protected core: restart stability

The 33 restart/startup incidents inventoried in TASK-20300
(`stability-inventory.md`, recalled with `happyranch recall --org happyranch TASK-20300 --fetch-output`)
repeatedly exposed three gaps: fail-closed admission causes with no clearer;
event-loop blocking on SQLite work or locks; and startup/recovery code never
exercised on real-size data. These protected paths require the restart-on-a-copy
QA step below so existing runtime history and unfinished work meet the PR head
before merge.

## Protected paths

Paths are relative to the repository root. Any PR touching a listed file requires
this QA step, in addition to the existing review and delivery gates.

### Admission

| Path | Why protected |
| --- | --- |
| `runtime/daemon/admission_causes.py` | Declares admission causes and their clearing owners for static admission-cause validation. |
| `runtime/orchestrator/host_supervisor.py` | Owns daemon-wide host admission, residue causes and generation-checked cause clearing, plus session containment and lease release. |
| `runtime/infrastructure/producer_admission.py` | Reads and persists producer/native-writer lifecycle evidence whose unknown or unsettled state prevents fresh work. |
| `runtime/infrastructure/thread_admission.py` | Reads and validates thread lifecycle and producer-closure evidence used to retain or release admission blocks. |

### Host supervision / reaping

The host supervisor listed above also owns host session supervision.

| Path | Why protected |
| --- | --- |
| `runtime/daemon/zombie_reaper.py` | Sweeps dead sessions and settles tasks; database work or lock waits here can freeze the daemon event loop. |
| `runtime/daemon/job_guardian.py` | Supervises original job process groups and deadlines independently of daemon survival, preserving identity and launch evidence. |

### Cleanup recovery

| Path | Why protected |
| --- | --- |
| `runtime/daemon/task_cleanup_recovery.py` | Publishes exact prior-boot task-producer closure so proven cleanup records can retire without losing uncertainty. |
| `runtime/daemon/host_cleanup_recovery.py` | Discovers and retries daemon-wide cleanup obligations and clears only their proven cause generations. |
| `runtime/infrastructure/host_cleanup_store.py` | Persists and discovers outstanding cleanup obligations; missing or unreadable evidence must never look empty. |
| `runtime/daemon/preparation_recovery.py` | Settles interrupted repository preparations only from original-owner and startup lock proof. |
| `runtime/daemon/thread_delivery_release_service.py` | Its startup owner captures and releases narrow prior-boot thread records under proven daemon exclusion before current-boot admission. |
| `runtime/daemon/job_recovery.py` | Recovers retained jobs and persisted waiters with bounded scans outside the event loop. |
| `runtime/daemon/job_settlement.py` | Owns retained-job death proof, terminal writes and waiter notification; uncertain ownership must remain blocked. |

### Startup / boot

| Path | Why protected |
| --- | --- |
| `runtime/daemon/app.py` | Lifespan orders startup recovery, worker admission, background reaping and shutdown. |
| `runtime/daemon/state.py` | Constructs process-wide supervision, attaches orgs and binds cleanup recovery before admission. |
| `runtime/daemon/org_state.py` | Loads each org's database and runtime owners, including startup recovery and held-org state. |
| `runtime/daemon/lifetime_lock.py` | Holds daemon-home exclusion through process exit and supplies conservative previous-boot proof. |
| `runtime/daemon/__main__.py` | Acquires the lifetime lock, builds state, runs startup sweeps and publishes serving/startup completion. |
| `runtime/workflows/sequential_settlement.py` | Owns startup and periodic DB discovery, closed-visit settlement, publication and offloading; runs before workers and on every reaper sweep, where regressions can cause startup stalls or DB-lock freezes. |
| `scripts/daemon.sh` | Starts and stops the daemon and confirms lifetime-lock release without unlinking the lock. |

### DB locking

| Path | Why protected |
| --- | --- |
| `runtime/infrastructure/org_access_fence.py` | Owns nonblocking shared/exclusive flock admission before org DB opening, database/inode identity checks and retained uncertain custody. |
| `runtime/infrastructure/database.py` | Owns shared SQLite connection construction, coordination and the database facade used by startup and runtime callers. |
| `runtime/infrastructure/db/_shared.py` | Serializes shared database calls through the RLock and defines lock ordering and timing. |
| `runtime/infrastructure/db/lock_diagnostics.py` | Wraps the native RLock and diagnoses holders/waiters without introducing another blocking lock cycle. |
| `runtime/infrastructure/db/schema.py` | Bootstraps and migrates existing databases at startup, where history size and old layouts affect readiness. |

## Required QA: restart on a runtime copy

For any PR touching a listed path, QA uses a **copy of the founder's live
runtime on the founder's machine, never the live runtime**. Use an isolated
daemon home and runtime registration so the copied daemon and its sessions
cannot operate on live state. Leave at least one unfinished session in the copy
(for example, a task/thread session in progress or state left by force-killing
only the copied daemon), then start the exact PR head on that copy. Preserve
the normal lifetime lock, native proof and recovery rules; do not clear holds
or cleanup evidence to obtain a pass. This requirement does not authorize
narrowing the daemon-wide admission block (THR-416 D2).

In the QA task's `output/<task_id>/` evidence, record the PR head SHA,
unfinished-session scenario, measurement methods and these observations:

| Observation | Required evidence / outcome |
| --- | --- |
| Boot time | Elapsed time from process start to startup complete (`Application startup complete` / `startup_total`). |
| Org loading | Every configured org loads; none is held or fails to attach. |
| Admission | Time from process start to admission open is **<= 60 s**. |
| Event-loop responsiveness | No event-loop freeze **> 2 s** during boot, recovery and the smoke actions; record the maximum observed gap. |
| Thread reply | One thread reply succeeds on the copy. |
| Task launch | One task launch succeeds on the copy. |

Record failures and unavailable measurements honestly; lint/static results do
not establish these outcomes. Keep evidence to sanitized timings and outcomes.
**Runtime copies stay on the founder's machine and are never uploaded to
GitHub, CI, artifacts or any external service.** Do not put copied databases,
WAL files, credentials or runtime trees in the QA evidence directory.

This is a **QA step, not a required CI check**. THR-291 required checks stay
lint/static only: `Source Boundary Lint` and `Web Lint (Node 24)`. Making the
restart exercise a required check is founder decision THR-416 D3 and is **not
approved**. Existing independent review, scoped QA and guarded merge gates
remain in force; see [CI and testing contracts](contracts/ci-and-testing.md).

## Keeping the list current

A PR that adds, moves or renames a protected-core file updates this page in the
same PR, with the concrete current path and a one-line reason. Include any new
admission cause-registry owner when it exists; do not list planned files.
