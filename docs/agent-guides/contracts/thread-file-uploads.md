# Private thread upload custody

Status: **P4 A1 foundations plus A2 operation service**. A3 restart recovery
and P5 publication calls, and PR B HTTP integration are separate planned slices.
The approved [large attachment spec](../../specs/2026-12-04-large-thread-attachments.md)
remains the contract. HTTP routes, raw-body ingress, connector and API mirrors
arrive in PR B. A2 is a synchronous domain service, with no HTTP endpoint. Existing 10 MiB writers retain their behavior. Large uploads
remain off; no capacity, warning, floor or retention value is provisioned.

## Implemented owner and callable components

`runtime/infrastructure/thread_file_operations.py` owns these foundations. Every
call is synchronous worker work; the HTTP adapter must keep snapshot/keyring
access, matching, hashing and SQLite work off the event loop. These components
remain usable independently; the A2 service below owns slots and cancellation.

| Callable | Contract |
| --- | --- |
| `UploadConfiguration.from_mapping(raw: object, *, legacy: bool = False) -> UploadConfiguration` | Closed strict model for exactly `private_thread_storage`, `private_thread_free_disk_floor_bytes`, `large_thread_uploads_enabled`; invalid input raises content-free `capacity_unconfigured`. No coercion of strings/Booleans to integers. `legacy=True` converts invalid settings into the unconfigured model so existing private writers can retain their current behavior. |
| `configuration.require_begin() -> PrivateThreadStorage` | Missing capacity/floor raises `capacity_unconfigured` first; complete settings with switch off raise `large_uploads_disabled`, for every file size. This gate alone is insufficient to authorize Begin: usage, proof and capacity reservation are still required. |
| `UploadOwner(...)` | Frozen authenticated permanent actor plus founder, task/session, or thread/integer invocation-row identity. Never accepts an invocation token or bearer. Caller authentication/revalidation is not implemented here. |
| `UploadDestination(...)` | Frozen draft UUID and either a thread ID or canonical unique permanent recipient tuple, 1..100, each at most 200 ASCII bytes. No thread creation. |
| `WholeFileCheck.from_org(root: Path, *, display_name: str, content_type: str | None, declared_size: int | None) -> WholeFileCheck` | After caller auth/config/capacity gates, select one `snapshot_for` snapshot and scan independently authored metadata. No operation/file/attachment allocation or persistence. |
| `check.add(index: int, data: bytes) -> bool` | Complete raw body, at most 2 MiB; sequential new bytes return True, exact replay False. Short chunk seals stream. Hash/carry/count advance once. Gap or wrong phase raises `invalid_order`; divergent replay makes the checker unusable with `chunk_conflict`. |
| `check.checked(byte_count: int, sha256: str) -> CheckedFile` | Exact declared/counted length and whole hash, including empty files. Exact repeat returns the same immutable receipt. This does not persist anything or create a file. |
| `receipt.chunk(index: int) -> tuple[int, bytes]`; `receipt.verify_chunk(index: int, data: bytes) -> None` | Compact pass-1 length/hash manifest; changed length or digest raises `source_changed` before any caller write. The caller still owns staging, write completion and final whole-file verification. |
| `check.discard() -> None` | Poison the checker and forget carry, manifest, digest, snapshot and metadata. Later work raises `operation_expired`; this is not reservation settlement. |
| `install_thread_file_schema(db) -> None` | Org initialization only, under `db._lock`, own `BEGIN IMMEDIATE`/COMMIT. Reject a caller-owned transaction. Reject partial/mismatched layouts without repair; DDL failure rolls back. |
| `validate_thread_file_schema(conn: sqlite3.Connection) -> None` | Read-only layout observation, including constraints/index predicates and unexpected triggers/indexes. Raises `UploadSchemaError('thread_file_schema_mismatch')`. No migration on GET or generic Database construction. |

`WholeFileCheck` is RAM-only and requires a single serialized owner. It does not
provide a concurrency lock. Pass 1 retains at most 65,535 carry bytes and 477
manifest entries of 36 bytes (four-byte length plus SHA-256), 17,172 bytes total.
It scans arbitrary MIME with the existing exact matcher across both network and
256 KiB windows, without joining independent metadata fields. It validates
snapshot budgets before retaining them. A usable retained key still matches;
genuine `key_locked` records that gap. Other store errors fail closed. A later
store failure or revision change cannot replace the pinned snapshot.

The new `UploadError` enumerates only the spec's closed error codes and status
mapping. Retryability requires the caller to supply positive certainty; its
default is false. `SecretError` preserves the existing exact secret-refusal
envelope and never supplies match details. Adapters must not expose validation
exceptions or their input dictionaries as diagnostics.

## Additive tables and planned state transitions

`OrgState.load` explicitly installs only `thread_file_operations_v1` and
`thread_file_usage_v1` before producers attach. P5 owns installation of
`thread_message_operations_v1` and `thread_file_bind_intents_v1`. Existing table
or column semantics do not change. Read-only opens may validate, never install.

The operation row has control/owner/destination/deadline/revision/reservation
fields. Its nullable admitted metadata, size, compact manifest, digest, snapshot
receipt and attachment ID are an all-or-none group, absent before clean EOF.
Before that receipt it cannot contain a staging inode/extent or stored bytes.
It includes create intent, identity, writer/cancel/cleanup facts, a send pin and
nullable eventual send/thread/message-sequence columns. The usage table has
epoch, reservation, object and cursor records with nonnegative counters,
operation uniqueness, identity uniqueness for an epoch, and release tombstones.
Legacy/guest reservations may use an opaque unique usage ID without a new-protocol
operation row; the optional operation foreign key is for protocol reservations.
The A1 capacity owner consumes usage records. The v1 layout is edited in place
because it has never been deployed; existing mismatched installations still refuse,
without automatic repair. Immutable reserve/release receipts and cumulative
materialization receipts, disk outstanding/inode/floor fields and settlement
state live in the same usage table, without another quota owner or table.

The A2 state vocabulary follows the required protocol: `checking → storing → finalizing → ready → bound`;
`cancelling` drains owned work, `failed`/`cancelled`/`expired` are terminal,
and `held` retains uncertain custody and accounting. A2 implements durable CAS transitions, 120-second byte inactivity and 24-hour
custody; status never renews either. Pins and bound transitions arrive in A3.

## Custody and restart boundary

After clean admission, stage only at
`<org>/threads/.upload-staging/<operation_uuid>/`, with generated names,
0700/0600, descriptor-relative no-follow regular single-link identity and
same-device publication. Refuse memory-backed filesystems before any byte write;
never use TMPDIR. Durable create intent precedes create, inode receipt follows.
Verify each complete pass-2 chunk before writing; verify whole length/hash again,
fsync file/directories, rename atomically, then COMMIT Ready metadata. Finish all
identity-changing work before P1 can read the eventual bound file.

| Crash window | Required A3 restart recovery (A2 never continues old-process rows) |
| --- | --- |
| Before Begin / lost Begin response | No file; original UUID distinguishes absent from checking reservation. |
| Pass 1 / secret refusal / clean EOF before manifest COMMIT | No persisted content. Restart fails nonrecoverable checking; release only after proven no file. |
| Manifest committed before create | Invalidate continuation; proven absence permits release. |
| Create before inode receipt | Name alone proves no ownership; hold/count the unreceipted object. |
| Pass 2 / ENOSPC / disconnect / cancel | Drain the actual worker; cleanup exact known staging only under the full reference/identity predicate. Never close another worker's descriptor or release its slot early. |
| Fsync / rename / Ready COMMIT failure | Verify prepared identity/length/hash; recover same Ready receipt only with safe commit proof, otherwise cleanup/hold. |
| Ready before send / expiry / Remove | Only never-bound, unpinned staging qualifies; failed sends retain Ready files. |
| Committed cancel / lost response | Return the same terminal tombstone; do not allocate or unlink again. |
| Unknown old process or fences | No cleanup/publication without existing exclusive daemon/org fences. |

Cleanup must prove terminal/expired state, no writer/pin, exact generated
single-link inode/extent/hash, and absence of **all** standard references and
committed send/bind receipts in one DB writer interval, including both rename
paths. Missing queries or uncertainty hold/count bytes. Recovery must be an
explicit fenced call, at most 100 operations or 10 seconds per batch. PR B will
wire startup recovery and the once-a-minute expiry tick after this exists.

## Capacity owner: exact A2 / P5 interface

Import from `runtime.infrastructure.thread_file_capacity`, which does not import
upload protocol, secret-store or daemon modules. `thread_file_operations`
re-exports the existing configuration/error names for compatibility. Callers
pass an `UploadConfiguration`; nothing reads live settings or activates policy.
All calls are synchronous worker work, outside the event loop.

```python
ThreadFileCapacity(runtime_root: Path, org_root: Path, db: Any)
capacity.reserve(usage_id: str, requested_bytes: int,
                 configuration: UploadConfiguration, *, protocol: bool,
                 operation_id: str | None = None) -> CapacityResult
capacity.fenced() -> ContextManager[None]
capacity.materialize(conn: sqlite3.Connection, usage_id: str,
                     allocation: FileAllocation, *, complete: bool = False) -> None
capacity.release(usage_id: str, *, proof: AbsenceProof | None) -> None
capacity.check_write(usage_id: str, configuration: UploadConfiguration) -> None
capacity.usage(configuration: UploadConfiguration) -> CapacityResult
capacity.inventory(*, restart: bool = False, batch_entries: int = 256) -> CapacityResult
FileAllocation.from_stat(info: os.stat_result) -> FileAllocation
FileAllocation(device: int, inode: int, size_bytes: int, allocated_bytes: int)
AbsenceProof(usage_id: str, device: int | None, inode: int | None,
             materialized_bytes: int, all_paths_absent: bool,
             no_writer: bool, no_references: bool)
CapacityResult(enforced: bool, warning: bool = False, used_bytes: int = 0,
               reserved_bytes: int = 0, requested_bytes: int = 0,
               custody: LegacyWriterCustody | None = None)
LegacyWriterCustody.recorded: bool
LegacyWriterCustody.close() -> None
```

`db` has the repository's `_conn` and `_lock`; the explicit org installer must
already have installed/validated the two v1 tables. `org_root` is an immediate
child of `<runtime_root>/orgs`. The runtime org directory is the exhaustive
same-filesystem ledger catalogue, including orgs not currently active. Every
org on that device must have readable usage storage; missing/unreadable storage
refuses as `usage_unavailable`, never contributes zero. Other devices do not
share this fence. All cooperative processes on this runtime use the same
persistent `.thread-file-capacity-<device>.lock`; never unlink it.

**Lock order is filesystem fence, then org DB lock, then SQLite transaction.**
The fence combines process-local RLock and cross-process flock. Never enter it
while holding a DB writer/lock. `reserve`, `release` and inventory checkpoints
own short transactions. Reservation COMMIT precedes **any file creation/write**.
Never hold the fence or a DB writer during transfer, inventory traversal,
hashing or fsync. `check_write` takes the same fence for its statvfs/inode probe.
Every configured private writer must invoke it before writing and at finalize; A2 calls it
before every chunk, after draining any previous writer. It reopens the private
root without following links and verifies its epoch-bound device/inode even with a cached epoch. It is a capacity check, not a staging identity or
secret-admission grant.
Other host writers can still consume space; A2 owns ENOSPC/short-write/fsync
handling and must retain uncertain bytes/accounting and never return Ready.

Configured P5 acquires `capacity.fenced()`, then `db._lock`, starts its own transaction,
publishes message/attachment rows and invokes `materialize(conn, ...)`, then
commits or rolls back before releasing those locks. Materialize neither starts,
commits nor rolls back that transaction, including when it refuses. The caller
must roll back all publication work on error. Pass a regular single-link fstat
receipt **after** a completed write, with cumulative bytes, not a delta; call
with size zero immediately after create to associate the inode before writing.
Pass `complete=True` when the actual final extent is known; this retires unused
unknown-length allowance and remaining disk overhead. Partial receipts move
landed allocation out of outstanding reservation; sparse/compressed extents
cannot discount more blocks than actually allocated. Duplicate identity across
active usage IDs refuses. A prior exact receipt is a no-op even after later
receipts; a changed receipt at the same cumulative count/completion flag refuses.
A caller rollback leaves the preexisting durable reservation counted.

**A2 configured order:** reserve/COMMIT, create, zero-byte fstat receipt, then
check_write before each chunk, completed cumulative fstat receipt after each
write, check_write at finalize, final write/hash/fsync and complete=True receipt.
Staging-to-Ready, Ready-to-bound and compensating same-filesystem renames need
**no capacity call or replacement receipt**, including a crash before the next
metadata COMMIT. Chmod and fsync likewise need no capacity receipt. A2/P5 still
own staging identity, custody, reference and publication transaction checks;
capacity grants none of those. P5 configured publication uses the caller-owned
fenced transaction above; it may replay the same final extent receipt, without
reopening a completed allocation. Further append is allowed only while active,
within the reservation, with the same check_write/cumulative-receipt order.
For cancel, failed cleanup or deletion: drain the writer, prove no references,
unlink every owned name, then release the exact usage with AbsenceProof; uncertain
proof holds all remaining counters. After any collision-induced invalidation,
restart inventory before new admission. Settle an old inode owner before
publishing a new allocation on reused numbers.

Reserve keys are opaque permanent writer IDs (not filenames/credentials), at
most 200 characters, excluding `@` and `scan:` prefixes. For protocol Begin, A2
uses known length or 1,000,000,000 for unknown length and the original operation
FK. Legacy/guest callers use `protocol=False` and normally no operation FK.
Reserve exact replay compares length, optional operation and protocol kind;
changed replay refuses. Configuration changes do not evict or enlarge existing
reservations. The large switch gates protocol Begin only. Complete valid
capacity settings enforce both policies for **every** private writer even when
large uploads are off. Missing/invalid settings refuse protocol Begin first as
`capacity_unconfigured`; valid settings with the switch off give
`large_uploads_disabled`. Legacy callers construct settings with `legacy=True`;
unconfigured `reserve` returns `enforced=False` with an explicit `custody` handle,
without changing their current file/seat/guest limits or requiring capacity
storage availability. They still perform today's writes and checks.

**P5 unenforced order:** reserve, retain `result.custody`, perform the existing
write and publication (or drain/finish rollback), then `custody.close()` in a
finally block. For `enforced=False`, use the existing write/publication path;
do not call configured `check_write`, `materialize` or `release` (no reservation
row was created). Never close while a worker can still write; cancellation must
first join/drain that worker. This path does no DB work and never waits for the
filesystem fence or inventory. It takes a nonblocking shared kernel lock on the
persistent per-org `.thread-file-writers.lock`, appends/fsyncs one content-free
byte per admission, and holds the descriptor through publication. Do not unlink,
truncate, replace, duplicate or transfer that lock/descriptor. The append size is
a durable admission sequence, not a byte-usage estimate. Kernel process death
releases custody; the next restarted inventory counts any crash leftovers.
Inventory takes nonblocking exclusive custody at both checkpoints, held through
COMMIT, and binds each epoch to the lock's device/inode/sequence. A writer that
finishes during traversal still changes that sequence and invalidates the scan.
Every cached-epoch use checks both exclusion and that sequence; missing tables
or the filesystem fence do not defeat this independent custody mechanism.

**P5/P10 unavailable-custody rule:** legacy admission always succeeds, including
when the custody file cannot be opened/locked/updated/fsynced; the handle then
has `recorded=False`. Such a result supplies no trustworthy invalidation proof.
P5 must hold its own org-wide configured-admission/activation barrier before
starting any unenforced writer, and keep configured admission and inventory
trust disabled if any writer reports `recorded=False`. After *all* unenforced
writers and publication workers have drained (or are positively dead), restore
safe storage/locks and force `inventory(restart=True)` to completion under that
barrier before configured admission can resume. Never restore an earlier cached
epoch or infer a drain from a timeout. P10 must apply the same barrier/fresh-scan
rule after every uninstrumented or uncertain period, including process restart
where that uncertainty cannot be durably remembered. This module cannot record
an obligation when all recording paths are unavailable. P5 must wire every
private writer before activation; no such wiring or activation is in A1.

Org accounting uses `used + reserved + incoming <= limit`; equality admits.
`refuse_files_over_10_mib` bypasses only that inequality for files <=10 MiB,
never filesystem floor or inode gates. `warning` is true at/above the warning
threshold using used plus outstanding logical reservations; it never refuses.
`usage(configuration)` supplies current warning/counts for selection/status.
CapacityRefusal (413) has exactly `{code,max_bytes,retryable,used_bytes,
reserved_bytes,requested_bytes,limit_bytes}`, with `max_bytes=None` and
`retryable=False`. It contains only this org's counts, no paths/names/other orgs.

Disk allowance is one copy rounded to f_frsize, plus 16 metadata/journal blocks
and one block per 2 MiB chunk (technical overhead, not policy values). Require
`f_bavail*f_frsize - all_org_outstanding - new_allowance >= floor`, equality
allowed. Keep one inode outstanding until its create receipt; zero available
inodes refuses, including chunk/finalize checks. A file already materialized
is reflected in statvfs and is not reserved again. The floor is subtracted once,
using the maximum of the supplied floor and active durable floors on this
filesystem, rather than summing floors across orgs. No total, warning, floor or
retention value is provisioned or recommended by this implementation.

Only reservation rows accept release/materialize/check_write; inventory object and
cursor IDs cannot be used to zero observed bytes. Release requires an explicit `AbsenceProof` for the exact usage/device/inode and
materialized extent, including all-path absence, no active writer and no standard
references. The caller proves these under its custody/reference rules, covering
both rename names; a missing attachment row is insufficient. No proof or any
uncertainty sets held and retains all counters. A later certain proof may settle
that hold. A successful release zeros only that reservation once and keeps a
replay tombstone; exact double release is a no-op, a changed replay refuses.
It never deletes observations by device/inode: those numbers can be reused by
another file. If any observation shares the numbers, invalidate the epoch and
require a restarted inventory. This handles both the real released object and
an unrelated replacement without losing bytes. This service never unlinks.

**A2 cleanup order:** drain the writer, prove no references, unlink every owned
name, then release the exact old allocation before publishing a new allocation
that reuses its inode. Materialization refuses duplicate device/inode across
unreleased usage IDs, including an already-unlinked old allocation. A scan
finishing between unlink and release counts the larger of the new occupant and
the old receipt, plus every outstanding reservation; it can overcount until the
old usage is released, never undercount. Settle the old
usage, publish the new cumulative receipt, then explicitly restart inventory as
needed. Uncertainty keeps the old reservation/hold; it never licenses reuse.

## Inventory and fail-closed choices

`inventory` scans only `<org>/threads` (historical founder/agent/guest private
files, staging and held objects). Shared Artifacts, task attachments and guest
transit caches outside that tree are excluded. Every directory ancestor is
opened descriptor-relative with O_NOFOLLOW. Non-regular/non-directory entries,
symlinks, cross-device entries, inaccessible or missing roots refuse. Hardlinks
are counted once by device/inode only after **all** links are found inside the
private tree with identical stat receipts; unknown outside links refuse.

The persisted cursor records pending paths, epoch/generation, verification
position, elapsed work, wall deadline, the observed private root device/inode,
and the writer-custody sequence. Root identity is rechecked on reserve (including
exact replay), usage, check_write, scan resume and scan completion. Directory
mtime, size and link count are not root-identity bindings: adding ordinary files
or subdirectories does not look like root replacement. Other out-of-band file
changes inside a still-identical tree between scans are outside this repair.
Each call handles at most 256 units;
each epoch discovers at most 100,000 entries and has at most 60 seconds, including
verification. A second no-follow pass verifies device/inode/mode/link count/size/
mtime/ctime for every observed path and directory. Incomplete calls raise
`usage_unavailable`; retry without restart resumes after process reopen. Unsafe,
changed, exhausted or concurrent-writer-invalidated epochs require explicit
`restart=True`, and remain unavailable meanwhile. Concurrent capacity mutations
advance a generation and fail the scan's final CAS. The walk never moves,
deletes or migrates bytes. Metadata checkpoints alone use short DB transactions.

Inventory and unreleased receipts count one maximum logical extent per
device/inode: `max(observed, materialized, held)`. Outstanding reservation bytes
are added **separately** and are never discounted by an observation, including
one from a reused inode. Only one physical file can occupy those numbers at a
time; a second unreleased reservation cannot materialize that inode. An old
absent allocation may overcount a smaller new occupant until proven release.
Release never deletes observations and invalidates colliding epochs. Therefore
rename, compensating rename, chmod, fsync and a scan between cumulative receipts
do not require matching receipt signatures or block later admission. Before the
create receipt, inventory counts any observed file independently and retains
the full unknown-inode reservation; temporary overcount is safe, and the zero
receipt associates the inode. Scan-time full stat/path verification, generation
checks, root binding and writer custody remain required; a rename **during** a
scan may invalidate it, after which a fresh scan counts once. This does not make
an unsafe or incomplete inventory usable.
Additional conservative bounds: 16 MiB serialized pending cursor, 1,000 runtime
org entries per filesystem probe and 1,000 cumulative materialization receipts
per usage ID. Exhaustion refuses; there is no silent zero/fallback. Integer
capacity values must fit nonnegative signed SQLite counters.

Capacity errors are `invalid_request` (malformed arguments), `operation_conflict`
(changed replay, wrong transaction/fence or identity), `capacity_unconfigured`,
`large_uploads_disabled`, `usage_unavailable`, `disk_capacity_unavailable`,
`operation_held` and the closed 413 `attachment_quota_exceeded`. Retryability
defaults false; only a caller with positive effect certainty may mark the generic
unavailable errors retryable. SQLite materialization errors leave the transaction
to the caller; they do not authorize publication or reservation release.

## Planned downstream slices

There is no live-config reader, writer wiring or activation in A1/A2.
A2 owns Begin-to-Ready/cancel/status/live slots/staging and live expiry; A3 owns
restart recovery and P5 pin/unpin/bound calls and subprocess custody windows. PR B owns HTTP/connector/API docs. The A3 APIs do not exist here. P5 uses the capacity signatures above when its writer integration is
commissioned, but must wait for A3 for pin/bound transitions. Existing readers
and writers keep their current behavior. Independent review, scoped QA and
manager merge remain separate gates.

The [bounded model](../../specs/formal/thread-files/README.md) explores required
upload/cancel/expiry/crash safety, with actual TLC results and negative witnesses.
It does not qualify the planned production lifecycle/recovery implementation;
A1 capacity arithmetic and inventory have separate executable checks.

Fail-closed choices where the spec is silent: reject unexpected objects attached
to either owned table; preserve exact SQL constraint/index tokens rather than
repair mismatches; include explicit chunk lengths in the compact manifest; scan
both supplied MIME and the normalized/extension-derived MIME independently.
Non-protocol writers may own a usage key without inventing an upload operation.
No capacity value, retention policy or activation choice follows.


## A2 operation service and PR B duties

Import `ThreadFileUploads` and `BodyAdmission` from
`runtime.infrastructure.thread_file_upload_service`. All methods are synchronous
worker-thread work, including status, snapshot selection, admission and inventory.
The constructor does not install tables or walk files. One service per org per
process; a second concurrent instance refuses `operation_conflict`.

```python
Revalidate = Callable[[], bool]
ThreadFileUploads(runtime_root: Path, org_root: Path, db: Any,
                  configuration: UploadConfiguration, *, clock: Callable[[], float] = time.time)
service.begin(operation_id: str, owner: UploadOwner, destination: UploadDestination,
              revalidate: Revalidate, *, display_name: str, content_type: str | None,
              size_bytes: int | None) -> dict[str, Any]  # exact Status
service.admit_body(operation_id: str, owner: UploadOwner, revalidate: Revalidate,
                   *, phase: str) -> ContextManager[BodyAdmission]  # checking or storing
service.check_chunk(body: BodyAdmission, index: int, data: bytes) -> dict[str, Any]
service.checked(operation_id: str, owner: UploadOwner, revalidate: Revalidate,
                *, byte_count: int, sha256: str) -> dict[str, Any]
service.store_chunk(body: BodyAdmission, index: int, data: bytes) -> dict[str, Any]
service.finalize(operation_id: str, owner: UploadOwner, revalidate: Revalidate) -> dict[str, Any]
service.status(operation_id: str, owner: UploadOwner, revalidate: Revalidate) -> dict[str, Any]
service.cancel(operation_id: str, owner: UploadOwner, revalidate: Revalidate) -> dict[str, Any]
service.expire_due(*, max_operations: int = 100, max_seconds: float = 10.0) -> int
service.refresh_usage(*, restart: bool = False, batch_entries: int = 256) -> CapacityResult
```

PR B authenticates before constructing `UploadOwner`; the callback rechecks the
same exact session/invocation, participation and destination gates. True means
live mutation authority. False is allowed only after **positive historical row
verification** for the receipt-only exception. Other refusals raise UploadError.
Status with False performs no fresh capacity/snapshot/inventory lookup. Never
pass unverified identities or treat a failed lookup as historical verification.
Revalidation occurs after a body and immediately before effect/receipt changes.
No raw bearer or invocation token enters this service or its rows.

Take `admit_body` **before** any network read/buffering. Retain the context through
read and the joined synchronous check/store call, including disconnect/cancel.
It may be handed between worker threads sequentially; do not call it concurrently or detach its worker. The context also joins an
in-flight domain chunk call before retiring its descriptor or slots. One admitted body accepts one chunk call. After
context exit, obtain status if cancellation drained the call. PR B owns strict
framing, cap+1 ingress, EOF, proof header parsing and event-loop offloading.

Daemon-global counters enforce 100 live operations (Ready and held count), 2
operations retaining scan state, 2 bodies, and 1 body per org/operation. There
are 20 live operations/org and 5/per permanent actor. These counters never hold
SQLite, scan, hash, write or fsync work. The exact operation lock serializes
workers. Cancel records cancelling and returns while that worker drains. The
worker serializes its last cancellation check and unlock with cancellation
COMMIT, so either the worker drains cleanup or the canceller acquires the idle
operation. Descriptors and live slots retire only after actual work ends and
reservation release follows absence proof. Status can run during final hash.
Retirement makes at most two passes to cover a cancellation race; persistent
storage failure never retains a worker or body slot. If even the held receipt
cannot commit, the old durable row, file, reservation and live slot remain
counted. Process-local pending row settlement is eligible for the next expiry
tick regardless of durable phase or deadline, or for explicit cancel once storage
works again. A committed held receipt remains counted for A3 reconciliation;
a tick does not infer deletion authority from restored storage.

Every worker admits its phase from a fresh row **under the operation lock**,
before writing writer_id or any other field. Pre-lock reads can only refuse or
return an already stored replay. A delayed `checked` that now sees storing,
finalizing, Ready or bound compares the original byte count and whole hash:
identical input replays the stored Status, changed input conflicts. A delayed
finalize that now sees Ready or bound returns the same attachment ID. Both paths
repeat the same owner and live authority checks as ordinary replay. Any other
unexpected phase returns a closed refusal. Replay and wrong-phase admission do
not enter failure/hold/retirement handling or touch the row or file. Begin owns
its initialization lock before its in-memory operation becomes visible, so a
competing identical Begin gets busy or a committed replay, never a transient
missing-row receipt.

Body failure handling and the active arrival timestamp belong only to the live
admission that owns that operation. Using an admission after its context ends
returns invalid_order without changing a later worker, even during its physical
write. Positional and keyword body calls take the same admission guard. A cancel
read or authority lookup failure before cancellation effects begin changes
nothing. Cancel/expiry admission still reads the current row inside its short
fenced transaction and does not wait for scanning/writing/hashing. Once drained,
cleanup rereads under the operation lock and proceeds only from cancelling;
another caller's held or terminal settlement never supplies deletion authority.

Begin performs settings, size, usage/floor and storage-type checks before pinned
metadata matching, then atomically commits the content-free owner and reservation.
`checked` commits the clean manifest and create intent, then creates generated
0700/0600 staging and commits its zero-byte inode receipt. Chunks match the full
pass-1 length/hash before write; short writes, ENOSPC, fsync failures and uncertain
COMMITs cannot become Ready. Before create/finalize phase commits, refusable
capacity admission leaves the preceding phase retryable, including an incomplete
inventory or an inventory invalidated by cancelling another upload. After a
create intent, physical write or finalizing COMMIT, every refusal settles through
failure cleanup or a counted held receipt; it cannot leave an idle unusable
storing/finalizing operation. This rule ends at a known successful Ready COMMIT.
An uncommitted inode receipt remains uncertain and
held, even with a process-local descriptor. A post-write authority/accounting
refusal fails the operation instead of allowing a replay to append those bytes
again. Exact acknowledged store replay still performs no write. Retirement
errors use the closed error protocol and preserve an original call error.
A read failure after terminal cleanup COMMIT cannot undo that terminal/release
receipt or leave a permanent pending hold retry against it. Cancellation before worker admission yields a closed operation_expired error.
Finalize reads the held descriptor in 64 KiB blocks,
checks authority/cancellation/custody at least every 2 MiB and at EOF, verifies
whole length/hash, syncs file/directories, uses an exclusive atomic rename,
syncs directories and commits Ready plus completed accounting. Ready replay does
not touch the file. After that transaction is known committed, caller mistakes,
late duplicates, authority refusal and descriptor/retirement bookkeeping errors
cannot move Ready to failed or held. Only explicit cancellation, custody expiry
or real file-identity uncertainty may retire that custody. The Ready transaction
already clears writer_id; retirement never writes it again. Descriptor numbers
are relinquished before close and closed at most once, even if close reports an
error after the kernel released the number. All remaining descriptors are tried
before the first close error is reported; a descriptor that actually stayed open
is an accepted leak. Ready close errors leave its row, file and accounting
unchanged, with no descriptor retry. A close error after cleanup unlink cannot
produce absence proof: the row remains held and counted. Failed row settlement
may retry on a tick, but close never retries. Directory traversal and legacy
writer custody follow the same close-once rule. The filesystem fence unlocks in
the existing order; an error closing its lock descriptor after COMMIT cannot
make committed data appear failed.
An uncertain Ready COMMIT still follows the conservative held path; a local
successful-commit marker is never inferred from a failed transaction. No
standard attachment row is created.

Run bounded `refresh_usage` slices in background workers before first Begin;
continue incomplete epochs with restart=False. Explicitly restart after unsafe
or invalidated epochs, particularly after cancel/release collides with an
inventory observation. Begin never inventories synchronously. A normal cancel
can invalidate capacity, so PR B must schedule another refresh until complete;
status then has capacity again. A2 removes its proven held empty UUID directory after file cleanup and syncs
the surviving parent; normal cancellation does not accumulate inventory entries.
Unknown orphan directories are never deleted here.

Tick `expire_due` each minute. It handles only operations owned by this service
process, at most 100 due candidates and a 10-second cooperative own-work/hash
budget. An active worker is asked to drain; its live slot remains occupied until
it returns. A tick whose cleanup hash budget expires leaves the operation
`cancelling`, with its file, descriptor, hash position, reservation and live slot
retained/counting. A later tick or explicit cancel resumes that exact hash; it
does not start again at byte zero. Each selected slice permits at least one
64 KiB read, so even a read slower than a tick makes progress. Individual
filesystem calls cannot be preempted by this cooperative budget. Actual custody
or reference uncertainty alone becomes held. Cancelling rows are revisited even
before their original timeout, preserving the first cancellation/failure/expiry
outcome and error. Failed retirement receipt work is also selected without
waiting for inactivity or custody expiry, even if its durable row still says
checking, storing, finalizing, ready or held.

Byte inactivity applies to checking/storing, including a completely stored file
whose client never calls finalize. Chunk arrival is captured when the complete
body enters check_chunk/store_chunk, before matching, hashing, writing or SQLite
work. Both that chunk's inactivity admission and its last_byte_at receipt use
that arrival time; a timely chunk is not expired by slow server processing.
A tick observes the active chunk's arrival while its receipt is being processed,
then returns to the durable byte timestamp when that call ends. Exact replay does not renew last_byte_at. Custody expiry and current authority
are still checked at effect boundaries. Once finalize is admitted and commits
`finalizing`, server hashing, syncing and renaming use the original 24-hour
custody deadline plus cancellation and live authority, without a client byte
inactivity timeout. Ready retains the same original custody expiry. Historical
nonterminal rows remain counted and mutation-refused (`operation_expired`); A3
must settle them under the existing exclusive daemon/org fences before reuse.
No restart recovery or P5 pin/unpin/bound API is supplied by A2. A3 must extend
standard-reference checking when P5's two tables exist; A2 holds on their presence.

Additional A1 capacity methods (existing wrappers unchanged):

```python
capacity.preflight(requested_bytes: int, configuration: UploadConfiguration) -> CapacityResult
capacity.reserve_in(conn: sqlite3.Connection, usage_id: str, requested_bytes: int,
                    configuration: UploadConfiguration, *, protocol: bool,
                    operation_id: str | None = None) -> CapacityResult
capacity.release_in(conn: sqlite3.Connection, usage_id: str, *, proof: AbsenceProof | None) -> None
```

`preflight` is content-free and does not reserve/walk. The two `_in` calls require
filesystem fence → org DB lock → caller transaction, and never commit/rollback.
They make owner/reservation Begin and terminal/release settlement atomic; callers
must roll back every effect on error. The undeployed v1 validator adds one partial index for active reservations.
Capacity totals merge two index-ordered cursors instead of allocating the full
100,000-object inventory dictionary during an active body. No column or
reserve/materialize/release accounting meaning changes. P5 retains the A1 materialize API, and must
wait for A3's upload pin/bind APIs.

All errors use UploadCode and its existing closed mapping; secret refusal retains
SecretError. Busy and wrong-phase calls do not invalidate accepted bytes. Divergent
check/store input invalidates the operation. Missing reference queries, unknown
P5 tables, changed/symlinked/hardlinked staging, unknown inode or COMMIT effects
remain held and counted. No automatic retryability is inferred from an exception.

Conservative choices: disk staging permits known local disk filesystem formats
only (Linux ext/XFS/Btrfs/ZFS/F2FS; Darwin local APFS/HFS); memory/network/FUSE/overlay
or unknown formats refuse before the first body. No TMPDIR staging. Only proven held empty UUID directories are removed; unknown directories remain. An uncertain transaction is held even if a later read might
suggest absence. The sole empty-Begin exception is positive fenced proof that
both atomic owner/reservation rows are absent and no file creation was possible;
then its retained process-local slot is released. An unreadable Begin outcome
keeps that slot pending until such proof or a held receipt can commit.
RAM retains at most 100 terminal operation objects per org,
in addition to live operations; persisted ID/owner/outcome tombstones are never
evicted or recycled. Once the in-memory Begin signature is gone, Begin refuses
operation_expired and the original owner reconciles through stored status.
Terminal cancel receipts still replay directly from SQLite. A Ready file is immutable until explicit cancel/expiry. Neither
these choices nor fixtures select policy defaults or enable uploads.

Standalone service checks: `uv run --frozen python scripts/test_thread_file_service.py -v`.
The actually written 1 GB/1-byte subprocess qualification is the same script with
`--qualify`; run it as a durable job. Existing A1 component/capacity scripts and
OpenAPI snapshot checks remain required. No new CI trigger or retired suite.
The TLA+ state vocabulary and ordering still match: clean → create intent → inode
receipt → verified write → fsync/rename → Ready, cancelling drains before deletion,
and uncertainty holds. Phase guards/replays and close-once descriptor retirement
stutter in that abstraction; no state or effect order changed in the overlap
repair. The model does not represent kernel descriptor reuse; the standalone
close-then-EIO cases check unrelated handles as well as upload custody.
The model does not represent two competing callers or stale pre-lock snapshots,
so its safety result is not a proof of those interleavings. A3 recovery/Pin/Bind
remain abstract model actions.
