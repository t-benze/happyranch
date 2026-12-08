# Private thread upload custody

Status: **P4 A1 foundations, A2 operation service, A3a restart recovery and A3b
caller-transaction pin/unpin/bound, B1 daemon lifecycle, B2 HTTP ingress and P5-A
send publication and P5-B legacy/guest publication**. B3 connector remains
a separate slice.
The approved [large attachment spec](../../specs/2026-12-04-large-thread-attachments.md)
remains the contract. B2 supplies daemon routes and generated wire types; B3
owns connector admission. A2 remains the synchronous domain service. Unconfigured existing
10 MiB writers retain their behavior. Large uploads remain off by default; P10 seeds fresh-org
capacity policy as described in [B1](#b1-daemon-lifecycle-and-file-only-settings).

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

## Attachment allocation diagnostic

`GET /api/v1/health` adds optional `attachment_allocations`:

```json
{"current_bytes": 0, "peak_bytes": 8388608, "domains": {
  "upload_ingress": {"current_bytes": 0, "peak_bytes": 8388608},
  "upload_processing": {"current_bytes": 0, "peak_bytes": 0},
  "legacy_multipart": {"current_bytes": 0, "peak_bytes": 0},
  "stream_read": {"current_bytes": 0, "peak_bytes": 0},
  "send_scan": {"current_bytes": 0, "peak_bytes": 0},
  "bookkeeping": {"current_bytes": 0, "peak_bytes": 0}
}}
```

These illustrative numbers describe payload bytes, not an admission limit or
measurement result. The aggregate peak is the high-water mark of simultaneously
live bytes, not the sum of each domain's separate historical peak. Peaks last
for the process lifetime; reading health never resets them. Older servers may
omit the field. This route already serves the mixed-load sampler and requires
no new authentication, permissions, state wiring, storage or configuration.

`attachment_allocation_gauge.py` owns a fixed set of domains and synchronized
current/peak counters. Leases retain only currently held buffers; a live identity
map deduplicates aliases across leases/domains, attributing storage to its first
live domain until its last release. The map is bounded by live attachment buffers
and the existing request/scan/read slots and snapshot/manifest bounds, with no
per-request history, IDs or content in health. Numeric leases account for exclusively owned storage such as the ingress
bytearray. Idempotent close uses the same lock as acquisition/update.
Retained checker/receipt value objects own their leases; explicit discard or the
last object reference releases them. Requests and native calls use contexts.

| Domain | Counted Python-owned payload storage and release boundary |
| --- | --- |
| `upload_ingress` | ASGI frame bodies while our reader holds them, accumulating bytearray and the final bytes copy, including their overlap. Frame references drop after copying; the bytearray drops before yielding. The final copy stays counted through JSON parse or the joined check/store worker, including repeated cancellation. Disconnect/error closes all reader leases and joins its pending receive. |
| `upload_processing` | Retained check snapshot values, network carry and mutable manifest; matcher slices/windows/carry during attachment checks; bounded native digest/recovery/unpin reads, including ordinary cancellation/expiry cleanup. Cleanup drops each read block before the next read and closes its lease on exception or sliced return. Borrowed ingress write/hash input has no duplicate storage charge. `os.write` and hash memoryviews allocate no Python body copy; kernel/native storage is outside this counter. Discard drops retained check state; native contexts end with the actual worker. |
| `legacy_multipart` | Explicit `UploadFile.read` results in private standalone upload and founder/agent multipart compose, including metadata file-field reads, held through admission and joined publication. Referenced private/shared file read copies are counted through their admission worker and dropped before reading the next reference. Shared tuple/list references to bytes count once. Success/error/cancellation releases only after the scan/snapshot worker actually retires; repeated cancellation cannot abandon that worker or continue publication. Matcher temporaries inherit this domain in the worker. |
| `stream_read` | Hash-read chunks and the response-owned chunk through ASGI send/backpressure. A failed/cancelled response explicitly closes its suspended iterator. Request end cannot release a chunk/slot still owned by a native worker; the worker's actual return retires it. No producer queue exists here. |
| `send_scan` | Pinned snapshot values through send/publication, descriptor scan/recovery chunks and matcher windows/carry. Early match/error explicitly closes the scan iterator; worker contexts retire on return. |
| `bookkeeping` | Immutable checked-file manifests through the receipt's lifetime and Python BLOB copies in upload-service rows through the row's lifetime. General Python object/metadata overhead is outside the payload-byte measure. |

The boundary excludes ASGI server/socket kernel buffers, framework internals
(including multipart parser/spool storage and transport queues), native hashing/
SQLite internals, Python object headers, bytearray spare capacity, allocator
overhead/fragmentation and page cache. It does not charge views or additional
references as new copies. Retained Ready/checking receipts can legitimately keep
current nonzero between requests; idle means those buffer owners have retired,
not merely that no HTTP request is running. A fully drained idle process returns
all domains to zero while retaining peaks.

QA samples `attachment_live_bytes = attachment_allocations.current_bytes` plus
the entire domain/peak block, using null when the field is absent. Compare the
gauge with the **daemon process** RSS/PSS and warmed idle baseline at the same
100 ms cadence; do not compare it with the harness/client process-tree sum.
Account separately for excluded server/framework/native allocations, allocator
retention, page-cache effects, observation skew and short peaks between samples.
Record the before/after process-lifetime peak (a past peak can dominate a later
campaign), idle recovery and plateaus across file lengths/concurrency. RSS/PSS
are not expected to equal payload bytes: explain the residual and independently
bound/measure excluded queues. This diagnostic alone does not qualify T25 or the
192 MiB budget; unmeasured allocations keep large admission default-off.

Focused checks use the existing standalone component venue, without a daemon,
lifespan, live org, provider, retired suite or general integration run:

```sh
uv run --frozen python scripts/test_thread_file_uploads.py AllocationGaugeCases -v
```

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
custody; status never renews either. A3b supplies pins and bound transitions below.

## Custody and restart boundary

After clean admission, stage only at
`<org>/threads/.upload-staging/<operation_uuid>/`, with generated names,
0700/0600, descriptor-relative no-follow regular single-link identity and
same-device publication. Refuse memory-backed filesystems before any byte write;
never use TMPDIR. Durable create intent precedes create, inode receipt follows.
Verify each complete pass-2 chunk before writing; verify whole length/hash again,
fsync file/directories, rename atomically, then COMMIT Ready metadata. Finish all
identity-changing work before P1 can read the eventual bound file.

Recovery is the explicit synchronous interface below. B1 constructs one service
on `OrgState.thread_file_uploads` after schema installation, before request
admission. The daemon retains its actual lifetime lock and org-access fence.
`__main__._build_state(..., lock_proof=...)` already forwards the original
`startup_lock_proof` through `DaemonState.from_runtime` and `OrgState.load`;
B1 retains that exact object, never constructs one. Background lifecycle calls
`recover` **off the event loop** in slices until `pending == 0`. No PID, age or
deadline substitutes for the real proof from `acquire_daemon_lock`.

```python
service.recover(proof: Any, *, max_operations: int = 100,
                max_seconds: float = 10.0) -> RecoveryResult
# frozen dataclass, only content-free fields:
# proven: bool; reason: str; settled: int; held: int; pending: int; pinned: int
```

Only exact `LockProof` instances with `proven is True` admit recovery. Missing,
unproven and duck-typed proofs return `proven=False, reason='lock_not_proven'`
without changing rows, files, cursors or counts. If `db._org_access_fence` is
attached, its existing `assert_held()` is checked before recovery and again per
selected row; a failed initial check returns `org_fence_not_held` with no effects.
An offline/synthetic DB without that attribute is accepted with the proven
lifetime proof; production PR B must retain the actual org fence. Recovery does
not acquire or manufacture either authority proof.

Persisted operation IDs must still be canonical UUIDs before any generated
path is opened; malformed historical names are held without filesystem access.
The queue contains only nonterminal rows captured by this constructor. New
operations of this process are never selected. Counts are cumulative over that
snapshot: `settled` includes adopted Ready and successfully released terminal
operations; `held` and `pinned` are rows examined and left counted; `pending`
is the remaining queue, including unfinished hashes or busy operations. A
concurrent recover returns current counts with `reason='recovery_busy'`.
An admitted slice returns `reason='recovered'`, even for an empty queue.
Arguments must be 1..100 operations and positive finite seconds <=10, otherwise
`invalid_request`. Each snapshot row is visited at most once per call; unfinished
work rotates to the back. Held/pinned rows are examined once per service
instance, so they cannot starve the rest or spin forever. Changed evidence for a
held row is reconsidered at the next service construction under fresh proof.
P5 settles its sends through A3b before upload recovery. Recovery never clears
a send pin; after_commit/tick can requeue an old unpinned row after P5 settlement.

| Kill window / durable state | A3a result under proven custody |
| --- | --- |
| After Begin COMMIT; mid check; clean EOF before manifest COMMIT / checking | No continuation. Prove generated names absent; fail with `operation_expired`, release reservation and live slot. An unexpected object is held. |
| Manifest COMMIT before create; after mkdir / storing without inode | Both generated names and any other children must be positively absent. An empty generated UUID directory may be removed. Then fail/`operation_expired` and release. |
| After create, before inode receipt / storing without inode, object present | Hold and count it. Generated name alone never proves ownership. |
| Mid chunk write; chunk written before receipt; all stored before finalize / storing with inode | Verify the recorded inode and every fully receipted manifest chunk; clean through `_cleanup`, then fail/`operation_expired` and release. See the bounded tail exception below. |
| After finalizing COMMIT, still at part / finalizing | Verify and clean the staging file; fail/`operation_expired`, release. |
| Rename before Ready COMMIT / finalizing, file at ready | Require fully stored `extent_bytes = store_bytes = size_bytes`, recorded device/inode/length/mtime, regular single link, our uid, 0600, exact generated path and whole SHA-256. Sync file/directories again; complete accounting and the same Ready receipt/attachment ID. Only ctime may differ after rename. The same exception admits cleanup at the Ready name regardless of the cancel flag; it never publishes Ready for a cancelled row or relaxes an already-Ready receipt. |
| After Ready COMMIT / ready | Require the complete recorded identity, length and whole SHA-256. Adopt for normal owner status/cancel/expiry; row, ID and original deadline unchanged. Missing, changed or misplaced files stay held/counting. Past-deadline Ready uses normal expiry cleanup. |
| After cancelling COMMIT / cancelling | Resume cleanup with the original durable outcome/error; release only after positive absence and reference proof. |
| Unlink before release COMMIT / cancelling | All generated names and children absent, verified surviving parents synced, and no reference permits release, preserving the original outcome/error. A storing or Ready inode unexpectedly missing is held, never treated as successful cleanup. |
| After terminal COMMIT / failed, cancelled, expired; bound | Not captured or touched. No repeated release, unlink or publication. |
| During recovery itself | Committed cancelling outcome, terminal/release and Ready receipts survive. A later process reopens under new proof; it finishes cancelling absence or re-verifies the file before any effect. |
| Held | Reconcile only on the same positive ownership/hash/reference predicate. Matching staging can be cleaned. A held row with `cancel_requested=1` and a durable `cleanup:failed/expired/cancelled` marker can also settle after all generated names/children are absent, surviving parents are checked and synced, and the reference check succeeds. An unmarked missing recorded inode, ambiguous prior outcome or uncertain object remains held/counting. Held never supplies authority to invent Ready. |
| Any pinned row | Untouched and reported in `pinned`, with reservation and live slot retained. |
| Unknown old process / unproven proof | No mutation or publication. |

Manager-selected interrupted-write exception applies **only to cleanup**, never
Ready: accept recorded device/inode, regular single link, our uid, 0600 and exact
generated path; every fully receipted chunk must match its clean manifest hash.
An additional unreceipted tail may be at most one protocol chunk and never exceed
`size_bytes`. A longer tail, changed prefix, wrong identity/mode/link/owner/path
or unknown sibling is held. Whole-file SHA-256 remains mandatory for Ready.

The terminal-intent cross below applies independently to cancel (`cancelled`, no
error), failure (`failed`, original error) and expiry (`expired`,
`operation_expired`). Each terminal admission commits `cancelling`,
`cancel_requested=1`, and its `cleanup:<outcome>` marker before the kill; the
inode/extent receipt remains the last committed one. No terminal intent may
adopt or publish Ready.

| File phase at that COMMIT and kill | Durable receipt and disk | Cold result for each of the three intents |
| --- | --- | --- |
| Nothing created: checking or manifest-before-create | No inode; no file or UUID directory | Sync surviving parents, prove absence/reference-free, preserve outcome/error, release bytes and slot. |
| UUID mkdir before create | No inode; empty generated directory | Remove empty directory, sync parents, same terminal settlement. |
| Created without receipt | No inode; generated `part` exists | Identity doubt: held, full reservation and slot retained, file untouched. |
| Partly stored | Inode and completed chunks; `part` with committed prefix, optionally one interrupted chunk tail | Verify identity, manifest prefix and bounded tail, clean; preserve terminal outcome/error and release. |
| Fully stored | Full inode/extent receipt; complete `part` | Verify whole SHA-256, clean, settle original outcome/error. |
| Finalizing before rename | Prepared full receipt; complete `part` | Same cleanup; no Ready completion. |
| Renamed before Ready COMMIT | Prepared full receipt with pre-rename ctime; complete `ready` | Only ctime may differ; equal dev/inode/length/mtime, full stored receipt, whole SHA-256 and all other cleanup guards required. Clean and settle original outcome/error. |
| Ready | Exact Ready receipt; complete `ready` | Verify exact receipt and whole SHA-256, clean and settle original outcome/error. |

| Second kill inside recovery, crossed with each terminal intent | Durable row / disk after kill | Next cold process |
| --- | --- | --- |
| During hash (partial, stored, finalizing, renamed, Ready) | `cancelling`, same marker/error; same file and receipt | Reopen and rehash from zero; same terminal settlement after full proof. |
| After unlink (same five phases) | `cancelling`, same marker/error; empty UUID directory | Prove all names absent, remove directory, sync surviving parents, reference check, release. |
| After UUID removal before sync (mkdir and those five phases) | `cancelling`, same marker/error; UUID absent | Open and validate no-follow surviving chain, fsync `.upload-staging` then `threads` before release. If `.upload-staging` is absent, sync `threads`. |
| Held renamed cleanup, including another kill at each of those three boundaries | Held marker/cancel flag is reconciled to `cancelling` before effects; disk as above | Same proof and original outcome; no Ready publication. |
| Sync or descriptor close fails after removal | `held`, marker/error and cancel flag preserved; names absent, bytes/slot counted | Next process uses that durable cleanup intent plus absence, parent sync and reference proof; settle. Failed sync releases nothing. |
| No inode receipt or no UUID directory | Hash/unlink or UUID-removal kill is unreachable | No invented inode proof or cleanup effect; follow the first table. |

Both absence paths sync outside the DB writer interval. Even when a prior process
already removed the UUID directory, recovery opens the surviving descriptor-relative
no-follow parent chain, checks the device and generated-directory owner/mode, and
syncs it before any release. A sync or close error retains counted custody. A
replaced inode, same-size changed bytes (even with mtime restored), changed mtime,
or hardlink at a cancelled row's Ready name stays held. Standard references,
pins and either P5 table retain the existing conservative custody rules. Legacy
missing outcome discriminators remain explicitly ambiguous as described below.

Cancellation COMMIT now uses the existing `writer_id` slot, after the worker is
asked to drain, for `cleanup:failed`, `cleanup:expired` or `cleanup:cancelled`.
This is the brief-authorized durable cancellation discriminator; no schema or
accounting field changes. The original `error_code` survives hold and restart.
Terminal COMMIT clears `writer_id`. Legacy cancelling rows with no discriminator
can derive cancelled from no error and failed from an unambiguous non-expiry
error. Legacy `operation_expired` could mean failed or expired: keep held, even
across another restart, rather than manufacture an outcome. Legacy held rows
whose outcome was already erased are also held.

Recovery retains the exact operation lock across hashing; status does not need
that lock. No service map lock, DB writer or filesystem fence spans hashing,
writing or fsync. Hashing uses 64 KiB reads and rotates cooperatively at the
call deadline, allowing at least one read per selected file. Individual native
calls cannot be preempted. Hash cursors and held descriptors resume across calls
in one process; after a kill, hashes restart from zero against freshly reopened
identity. Durable phase/outcome/release progress survives that kill. Recovery
never resumes upload chunks and never starts a capacity inventory. It works with
capacity unconfigured, switched off or incomplete. `_cleanup`, `StagingFile` and
the existing capacity accounting remain the only deletion/release path: fresh
row under the operation lock; filesystem fence -> DB lock -> transaction;
reference check and unlink in one writer interval; descriptor relinquished before
one close; live slot returned only after real settlement. Both P5 table names
still conservatively prevent deletion. Sent/standard-referenced files are never
deleted by this slice.

Standalone recovery checks:
`uv run --frozen python scripts/test_thread_file_recovery.py -v`.
`--qualify` actually writes 1,000,000,000 bytes in a child, SIGKILLs it after
rename, then cold-recovers and independently censuses/hashes the bytes, usage and
slots, reporting time and peak RSS. Run qualification as a durable job. Test-only
wrappers stop at the real effects; no product kill hook or test-only export.

## A3b: exact P5 transaction interface

Import `PinnedFile`, `UnpinProof`, `BoundReceipt` and `ReferenceCheck` alongside
`ThreadFileUploads`. All calls are synchronous, off the event loop. These are
internal custody facts, never HTTP response objects or caller-selected paths.

```python
ReferenceCheck = Callable[[sqlite3.Connection, str, str | None], bool]
service.pin_in(conn: sqlite3.Connection, operation_id: str, owner: UploadOwner,
               destination: UploadDestination, send_id: str,
               revalidate: Revalidate) -> PinnedFile
service.prepare_unpin(operation_id: str, send_id: str) -> UnpinProof
service.unpin_in(conn: sqlite3.Connection, operation_id: str, send_id: str,
                 *, proof: UnpinProof | None = None) -> None
service.bound_in(conn: sqlite3.Connection, operation_id: str, owner: UploadOwner,
                 send_id: str, thread_id: str, message_seq: int) -> BoundReceipt
service.after_commit(operation_ids: Iterable[str]) -> None
```

`PinnedFile` is frozen: `operation_id`, `attachment_id`, `display_name`,
`content_type` (nullable MIME), `size_bytes`, `sha256`, `receipt` (device, inode,
length, mtime_ns, ctime_ns), and `source` (generated absolute Ready `Path`).
`BoundReceipt` is frozen: `operation_id`, `attachment_id`, `send_id`, `thread_id`,
`message_seq`. `UnpinProof` is a frozen, process/service-specific return proof
with operation/send/revision and the observed Ready receipt; do not serialize,
persist, expose or construct it from untrusted input. After restart prepare it
again using the new service. None contains credentials or file bytes.

Every `_in` call requires, in order, `service.capacity.fenced()`, `db._lock`,
then the caller's open SQLite writer transaction on `db._conn` (normally
`BEGIN IMMEDIATE`). Missing fence, owned DB lock, transaction or exact connection
refuses. They never acquire/wait for an operation lock, commit, roll back, hash,
sync, change counters or mutate process memory. Caller rollback restores every
row; **roll back the whole transaction on any file refusal**, including the
first four pins/binds when file five fails. Hold the fence and DB lock until
COMMIT/ROLLBACK, then release both before `after_commit` or preparation/scanning.
The operation row revision CAS in this writer interval decides pin vs cancel
and expiry. Finalize completes all identity changes before Ready COMMIT; its
closing steps only retire descriptors and cannot invalidate a pin.

Pin requires this process's local or adopted operation, exactly equal immutable
owner, draft and destination, live revalidation, Ready without cancellation or
cleanup/writer/binding facts, completed inode accounting, and a future custody
deadline. A new pin verifies the exact no-follow Ready receipt, 0600, current
uid and one link. Same send UUID replays the same stored facts (including after
a move); another send conflicts without changes. P5 must still verify/scan the
frozen source descriptor and whole SHA under its fresh current secret snapshot.
A pin is not proof of fresh content or send authority. Pinned status stays Ready;
cancel refuses without changing its row, expiry excludes pins before its LIMIT
so they cannot starve other rows, and recovery leaves pins for P5 settlement.

Unpin needs neither live session authority nor local/adopted process ownership.
Only its holding send can unpin. Already unpinned Ready is an unchanged no-op;
late old-send calls cannot remove a newer pin, and bound always refuses. A file
that never moved can use `proof=None`: exact Ready stat is sufficient, no hash.
After move-back, ctime changes. **Before opening a fence, DB lock or transaction**,
call `prepare_unpin`; it opens only the generated Ready name, verifies the same
device/inode/length/mtime, uid, 0600 and single link, and hashes the whole file
in 64 KiB blocks if ctime differs. Changed bytes or any other mismatch refuses.
`unpin_in(..., proof=proof)` rechecks revision/send and the complete prepared
stat at Ready before refreshing the receipt and clearing the pin atomically.
A changed/missing/unprovable file stays pinned and counted. Preparation never
renames or updates a row, and its hash holds no writer custody.

Bound requires this process's local/adopted Ready row and this send's pin;
a thread destination must name the same thread. P5 first inserts the actual
message, matching standard scoped attachment metadata and message reference in
the **same** transaction. Bound requires all three to be present, then no-follow
opens the destination `<org>/threads/<thread_id>/attachments/<attachment_id>`,
verifies the recorded device/inode/length/mtime, uid, 0600 and single link,
rechecks the destination directory/path, and proves the Ready slot has no file.
P5 owns exclusive same-device moves, whole-hash identity and file/both-directory
sync before this transaction. Bound records the new receipt, send/thread/seq and
clears the pin once. Identical bound replay returns its stored receipt without
local memory or new authority; different input conflicts. A pinned file may
bind after its custody deadline because P5 rechecks authority itself. Bytes stay
in the existing complete reservation exactly once; no new reservation or quota
arithmetic occurs.

P5 send order:

1. Serialize the send ID and freeze its 1–5 operation IDs, owner/destination and
   request. In one short fenced writer transaction pin all files; COMMIT.
2. Outside all writer custody, select one fresh snapshot and scan frozen
   metadata/text and every source descriptor; verify receipt/whole SHA.
3. Revalidate send authority. Write P5's durable send/move intents and COMMIT.
   Exclusively rename each source to its generated real-thread destination;
   sync files and both source/destination directory chains outside DB custody.
4. Revalidate current send gates. In one fenced caller transaction insert
   thread/message, standard attachment rows/references, P5 send receipt and all
   `bound_in` calls, plus existing proof/delivery effects; COMMIT everything.
5. After releasing writer custody call `after_commit(ids)`. It reads stored
   rows, returns bound live slots and retires checked-file memory through the
   existing bounded terminal cache. It is idempotent. Missed callbacks are repaired by the minute `expire_due` tick.

On confirmed failure before the message COMMIT, P5 first excludes a committed
send receipt, compensates every moved inode back to Ready and syncs both chains.
Prepare each moved-back file outside locks, then in a short fenced transaction
call all `unpin_in` calls and settle/remove P5's outstanding references; COMMIT,
then `after_commit`. Never compensate a committed/unknown message. Keep uncertain
files pinned/counted and report held. A new send ID may retry only after P5's
old send is confirmed terminal. No automatic send occurs here.

At startup retain the existing proven daemon lifetime/org-access fences,
construct the service, and let **P5 settle its sends and move intents first**:
committed messages remain bound; positively uncommitted moves return/prove/unpin
as above. Only then call `recover(proof)` until pending is zero. If recovery
already observed an old pinned row, `after_commit` requeues its now-unpinned
Ready row; a missed notification is also repaired by `expire_due`. Held rows
are not repeatedly rescanned. P5 owns its two tables/installers, send-ID
serialization, request digest/receipt, authority/secret checks, exclusive moves,
durability, compensation and uncertain-send handling; A3b builds none of those.

Supply `reference_check(conn, operation_id, attachment_id)` at construction. It
runs inside each cleanup writer interval and must query **both** P5 tables for
any send or move-intent reference to either identity. Return exactly `False`
only for positive no-reference proof; `True`, `None`, integer zero, errors or
other uncertainty hold deletion and bytes. If either P5 table exists without a
checker, deletion holds. With no P5 tables and no checker, the earlier behavior
remains. The checker cannot override mandatory standard-table, pin or stored
send/thread/message reference checks. Missing standard queries also hold.

Standalone binding checks and the test-only P5 stand-in:
`uv run --frozen python scripts/test_thread_file_binding.py -v`.
`--qualify` actually writes 1,000,000,000 bytes, pins, moves out/back, prepares and
unpins, checks the whole disk SHA and unchanged usage, and reports preparation,
inside-transaction/through-COMMIT times and peak traced memory/RSS. Use a durable
job for qualification. Real SIGKILL/cold-process cases cover pin COMMIT, subset
and all renames, message COMMIT before notification, move-back before unpin and
unpin COMMIT before notification; P5 stand-in settlement precedes recovery.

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
unconfigured `reserve` returns `enforced=False` with an explicit `custody` handle
only for files up to 10,485,760 bytes (10 MiB); larger requests refuse with
`capacity_unconfigured`. Within that bound it does not change current
file/seat/guest limits or require capacity storage availability. These callers
still perform today's writes and checks.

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

**P5/P10 unavailable-custody rule:** unconfigured legacy admission within the
10,485,760-byte bound always succeeds, including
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
A2 owns Begin-to-Ready/cancel/status/live slots/staging and live expiry; A3a adds
explicit restart recovery and subprocess custody windows. A3b owns P5
pin/unpin/bound calls. B1 owns startup/tick/close; B2/B3 own HTTP/connector/API docs.
P5 uses the capacity and A3b pin/unpin/bound signatures above when commissioned.
Existing readers and writers keep their current behavior. Independent review, scoped QA and
manager merge remain separate gates.

The [bounded model](../../specs/formal/thread-files/README.md) explores required
upload/cancel/expiry/crash safety, with actual TLC results and negative witnesses.
It does not qualify production wiring or concrete filesystem recovery;
A1 capacity arithmetic and inventory have separate executable checks.

Fail-closed choices where the spec is silent: reject unexpected objects attached
to either owned table; preserve exact SQL constraint/index tokens rather than
repair mismatches; include explicit chunk lengths in the compact manifest; scan
both supplied MIME and the normalized/extension-derived MIME independently.
Non-protocol writers may own a usage key without inventing an upload operation.
No capacity value, retention policy or activation choice follows.


## B1: daemon lifecycle and file-only settings

P10 seeds fresh org skeletons with the approved capacity policy: limit
50,000,000,000 bytes, warning 40,000,000,000 bytes, free-disk floor
10,000,000,000 bytes and `refuse_files_over_10_mib` (10,485,760 bytes).
`large_thread_uploads_enabled` remains false. Examples with any explicit upload
key preserve their entire block, including partial/invalid policy; existing orgs
are never silently seeded. See [capacity policy](../runtime-and-configuration.md#thread-upload-file-settings-p4-b1-p10)
and [operations](../runtime-and-configuration.md#private-thread-storage-operations)
for existing-org installation and the unavailable-custody drain/fresh-scan barrier.
There is no settings page, API field, environment override or seed into
`org_settings` for these names. No live activation follows from source delivery.

On each org load, `thread_file_lifecycle.read_configuration(path: Path) ->
UploadConfiguration` projects exactly three existing top-level keys from
`<runtime>/orgs/<slug>/org/config.yaml`: `private_thread_storage`,
`private_thread_free_disk_floor_bytes`, `large_thread_uploads_enabled`. It passes
them through `UploadConfiguration.from_mapping`. All three must be present and
strictly valid; missing/partial/null/wrong-type/unreadable input leaves the whole
service unconfigured. Invalid input logs one content-free warning for this
reader, without paths, values or exception text. Ordinary missing settings are
quiet. Complete valid settings with the switch off retain the disabled gate.
Changes take effect only when the org is next loaded. Existing settings saves
preserve these file keys; they neither seed nor rewrite them into the DB.

Only the unconfigured lifecycle skips the inventory walk and retains the legacy
fallback through 10,485,760 bytes. Configured orgs inventory for small-file
accounting even while large uploads are off; their legacy/guest writers enforce
the configured total policy, disk floor and inode gates. Construction reads
installed operation rows so old custody stays counted. Proven recovery may inspect those specific old
journals. The first configured usage refresh
starts immediately after recovery, beginning a fresh epoch rather than trusting
a complete epoch from an earlier attachment. Each minute starts another fresh
bounded epoch, covering cancellation/release and invalidated observations.
Expiry's post-COMMIT bookkeeping waits for an unrelated DB writer before
checking transaction state, then releases the DB lock before operation locks.
It still refuses callers holding their own fence, DB lock or transaction.

B2 uses the exact admission interface below, retaining it through ingress and
all joined worker returns (including disconnect/cancellation):

```python
state.thread_file_request(org: OrgState) -> ContextManager[ThreadFileUploads]
# Yields the same object as org.thread_file_uploads.
service.close() -> None                  # synchronous; off-loop to drain
service.assert_idle() -> None            # read-only detach preflight
```

`thread_file_request` reuses `DaemonState.capture_orgs(..., original=org)` reader
custody, adds shutdown admission and a joined request count. An admitted reader
makes removal/swap refuse before upload closure; a stale/retiring org or stopped
daemon refuses before DB access. B2 must authenticate/revalidate as described
below and offload every service call. The guard grants no caller authority.

Startup order:

1. Acquire the real daemon lifetime lock; load each org under its org-access fence.
2. Install thread-file tables and construct `OrgState.thread_file_uploads`
   using file settings and the P5 reference-check hook.
3. Once usable, schedule each org's independent background lifecycle from
   lifespan runtime wiring (and after dynamic add/swap). Startup never awaits
   upload recovery/inventory; another org gets its own worker.
4. With a proven original startup lock, run
   `settle_sends_before_recovery(org: OrgState, proof: LockProof) -> int` off-loop.
   It settles send/move intents and returns the pending send count; continue
   until zero before upload recovery. `reference_check_for(org: OrgState) -> ReferenceCheck | None`
   supplies the installed P5 owner's both-table checks at construction. P5 also
   owns installation of its tables.
5. Recover in <=100-operation, one-second cooperative slices until pending is
   zero, then run the expiry/refresh tick. Refresh configured usage in <=256-entry
   slices until complete. Hash/disk/SQLite work runs on workers; each pass holds
   org reader custody until native return.
6. Expire once a minute after recovery completes, including between long refresh
   slices, then refresh. Incomplete cursor progress continues; an unsafe/invalidated epoch
   gets one restart per pass, then minute backoff. Repeated errors/no-progress
   recovery defer instead of spinning or losing the loop. These cooperative
   budgets cannot interrupt one blocked filesystem call.

A later-loaded org (dynamic add, remove/re-add, runtime swap) has **no startup
proof**, even in a process that acquired one for other orgs. Its historical rows
stay counted and mutation-refused until the next daemon start; a content-free
warning reports their count. New independent operations can still use complete
accounting. No proof is invented or borrowed. P5 settlement may requeue an old
unpinned row through `after_commit`; only the original proven attachment may
recover it in this process.

Stop order:

1. Fence daemon/request admission before the first await.
2. Stop per-org timers and cooperatively finish each active recovery, inventory
   or tick slice. Join the actual worker even after repeated cancellation.
3. Finish admitted B2 request lifetimes and service callers; `service.close`
   refuses new calls, drains workers, discards RAM checks and closes detached
   descriptors once each. Return this org's live/scan/body slots and exclusive
   process service registration, permitting remove/re-add.
4. Finish existing daemon runner/job/diagnostic drains, then close each org DB
   and org-access fence. Lifespan and `close_all` retain their complete shutdown
   task through repeated caller cancellation and re-raise only afterward.

Close performs no unlink, upload failure, release-accounting or durable-row
change; normal finishing workers may commit their own receipts. The next daemon
start recovers retained rows. Removal/swap upload preflight is read-only: active
requests/background workers cause an atomic refusal with uploads still usable.
Idle removal/swap cancels the timer and closes the service before its DB. Shared
org close also cancels the old dashboard timer, so runtime replacement does not
leave lifespan waiting for that retired scheduler.

Standalone verification (disposable HOME, daemon-home, port and real lifetime
lock; real `DaemonState`/`create_app` lifespan, no service-manager/main entrypoint):

```sh
uv run --frozen python scripts/test_thread_file_lifecycle.py -v
uv run --frozen python scripts/test_thread_file_lifecycle.py --qualify
```

Covers config/preservation, startup/restart, two orgs, remove/re-add/swap, busy
refusal, chunk/hash/background overlaps and repeated shutdown cancellation.
SIGKILL children cover checking/storing/finalizing/Ready then a new lifespan with
rows/files/usage/slots/directory census. `--qualify` writes 1,000,000,000 bytes
and records worst loop and ASGI response delays during its real recovery hash.
This is maker evidence, not independent QA, whole-daemon process/service-manager
or host power-loss qualification. Long/full runs use durable jobs; general
integration remains SKIPPED, retired suites/ad hoc Product E2E remain excluded.

## A2 operation service and B2 duties

Import `ThreadFileUploads` and `BodyAdmission` from
`runtime.infrastructure.thread_file_upload_service`. All methods are synchronous
worker-thread work, including status, snapshot selection, admission and inventory.
The constructor does not install tables or walk files. One service per org per
process; a second concurrent instance refuses `operation_conflict`.

```python
Revalidate = Callable[[], bool]
ThreadFileUploads(runtime_root: Path, org_root: Path, db: Any,
                  configuration: UploadConfiguration, *, clock: Callable[[], float] = time.time,
                  reference_check: ReferenceCheck | None = None)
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

Tick `expire_due` each minute. It first repairs missed post-COMMIT slot return
and old-pin recovery requeue from stored rows. Expiry itself handles operations
owned by this service process, at most 100 due candidates and a 10-second cooperative own-work/hash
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
settles them only through the explicit `recover` call under the existing fences.
A3 supplies explicit recovery and the P5 transaction interface described above.
P5 supplies the reference checker for its two tables; their presence without that
checker conservatively holds deletion.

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
so its safety result is not a proof of those interleavings. A3a recovery now refines the Recover action: pins remain unchanged, cancelling
preserves its outcome, and prepared Ready does not need renewed upload authority.
ReconcileHeld abstracts fresh positive full proof for a formerly held inode or a
marked cleanup absence. `cleanupIntent` persists the terminal discriminator;
`CleanupUncertain` represents a held receipt after removal/close uncertainty.
The cold-process scripts check concrete directory fsync ordering and failure.
Host/filesystem crash durability is neither modeled nor experimentally tested.
Pin/Bind and the return/prove/Unpin sequence model the A3b/P5 boundary.
The model README records this revision's eight invariants and four negative
witnesses. The finite model still abstracts
hash cursors, cooperative time, inode/tail proof details and process memory.

## B2: HTTP routes and wire types

`runtime/daemon/routes/thread_files.py` owns request-only handlers. They bypass
only the legacy content-boundary parser/422 adapter, retain its secret-refusal
OpenAPI documentation, and return the protocol's closed errors. No old upload,
send, bind, guest, shared, connector or UI behavior changes. Large admission
still requires file-only explicit capacity and the enabled switch; nothing is
installed by B2. The new protocol (including small files) requires configuration;
existing ≤10 MiB endpoints keep their prior behavior.

Let `B=/api/v1/orgs/{slug}/thread-file-operations`. Every request requires the
existing `Authorization: Bearer …` and `X-HappyRanch-File-Proof`. The latter is
**unpadded base64url of UTF-8 Control JSON**, at most 4096 decoded bytes; aggregate
request headers are limited to 16 KiB. Proofs never go in URLs, logs or receipts.
The header is required on control calls as well as chunks/capabilities, enabling
actor authentication before body ingress. Control bodies repeat the identical
proof; mismatch is 401 `proof_invalid`. No query parameters are accepted.

| Method and exact path | Request | Success |
| --- | --- | --- |
| `PUT B/{operation_id}` | Begin | 201 new Status; 200 identical in-process replay |
| `PUT B/{operation_id}/check/{index}` | raw `application/octet-stream` | 200 Status after full bounded check |
| `POST B/{operation_id}/checked` | EndCheck | 200 storing Status after clean EOF/manifest/create receipt |
| `PUT B/{operation_id}/store/{index}` | raw `application/octet-stream` | 200 Status after full-chunk verification and write receipt |
| `POST B/{operation_id}/finalize` | Control | 200 ready Status; identical attachment ID on replay |
| `POST B/{operation_id}/status` | Control | 200 current stored Status; no mutation |
| `POST B/{operation_id}/cancel` | Control | 200 terminal Status, or 202 cancelling while an owned worker drains |
| `GET /api/v1/orgs/{slug}/thread-file-capabilities` | header only | 200 Capabilities |

All JSON bodies are ≤65,536 actual UTF-8 bytes, `application/json`, closed and
strict. Duplicate keys at any depth, nonfinite numbers, Boolean/string counts,
unknown fields/versions, malformed UUIDs and unsupported framing are refused.
`Content-Encoding` must be identity; chunk bodies are ≤2,097,152 actual bytes.
Content-Length over the relevant cap refuses before read; absent length is
counted from actual ASGI frames and stopped at the first cap+1 observation.
Server HTTP framing errors before ASGI admission remain transport refusals;
truncated requests cannot produce a successful chunk receipt.

Closed request objects (all members required):

```text
Proof = {kind:"founder"}
      | {kind:"task",agent_id,task_id,session_id}
      | {kind:"invocation",agent_id,thread_id,invocation_token}
Control = {version:1,proof:Proof}
Destination = {kind:"thread",draft_id:UUID,thread_id}
            | {kind:"compose",draft_id:UUID,recipients:[permanent IDs or "@founder"]}
Begin = Control + {destination:Destination,display_name,content_type:null|string,size_bytes:null|integer}
EndCheck = Control + {byte_count:integer,sha256:64 lowercase hex}
```

Recipient sets have 1..100 unique ASCII IDs (≤200 bytes each), canonicalized and
rechecked against current identities. Filenames retain the existing 200-character
validation and MIME is ≤255 ASCII bytes. `size_bytes=null` reserves 1 GB. Known
or actual total 1,000,000,001 refuses 413 with `max_bytes=1000000000`. Indices
are canonical decimal 0..476; a short chunk seals pass 1, and EndCheck is always
required. Zero bytes sends no check/store chunks and still checks/finalizes.

The exact successful bodies are:

```text
Status = {version:1,operation_id,state,check_bytes,store_bytes,size_bytes:null|integer,
 chunk_bytes:2097152,next_index,expires_at:UTC ISO string,attachment_id:null|string,
 sha256:null|string,capacity:null|{used_bytes,reserved_bytes,limit_bytes,warning_bytes,warning:boolean},
 error:null|Error|ContentRefusal,committed_message:null|{thread_id,message_seq,send_id}}
Capabilities = {version:1,max_file_bytes:1000000000,max_files:5,chunk_bytes:2097152,
 large_uploads_enabled:boolean,capacity_configured:boolean,streaming_reads:boolean}
Error = {code,max_bytes:null|integer,retryable:boolean}
CapacityError = {code:"attachment_quota_exceeded",max_bytes:null,retryable:false,
 used_bytes:integer,reserved_bytes:integer,requested_bytes:integer,limit_bytes:integer}
ContentRefusal = {code:"org_secret_content_refused",message:string}
Refusal = {detail:Error|CapacityError|ContentRefusal}
```

States are checking, storing, finalizing, ready, bound, cancelling, failed,
cancelled, expired and held. No Status is a send receipt until P5 commits bound.
Begin's mapping has a transport-only `.created=True` attribute only when its
atomic new-operation branch wins; it is never a serialized Status field.

Protocol refusals use `Refusal` with `Cache-Control: no-store`. Generic errors
retain exactly the three `Error` members. A confirmed quota 413 uses the separate
seven-member closed `CapacityError`, reporting the refusing org's actual
used/reserved/requested/limit bytes. The fixed secret 409 uses `ContentRefusal`:

| HTTP | Codes |
| --- | --- |
| 400 | `invalid_request`, `invalid_order` |
| 401 | `authentication_required`, `proof_invalid` |
| 403 | `not_participant`, `operation_owner_mismatch` |
| 404 | `operation_not_found` (also unknown org without listing orgs) |
| 409 | `operation_conflict`, `chunk_conflict`, `source_changed`, `proof_consumed`, `thread_not_open`, `operation_not_ready` |
| 410 | `operation_expired` |
| 413 | `attachment_too_large`, `attachment_quota_exceeded` |
| 422 | `too_many_attachments`, `invalid_metadata` |
| 429 | `upload_busy`, plus `Retry-After: 1` |
| 503 | `store_unavailable`, `large_uploads_disabled`, `capacity_unconfigured`, `usage_unavailable`, `disk_capacity_unavailable`, `operation_held` |
| 507 | `disk_full` |

`max_bytes` is 1000000000 only for `attachment_too_large`, otherwise null.
Refusals conservatively set `retryable=false`, except `upload_busy=true` after
positive non-admission. Clients must reconcile Status before deliberately
retrying uncertain effects. Secret refusal is the unchanged **fixed 409**
`{"detail":{"code":"org_secret_content_refused","message":…}}` envelope in
[org secrets](../org-secrets.md#content-admission), also no-store. It contains no
filename, location, value, secret identity/count or exception text.

Authority and custody:

- Bearer, org and actor proof are checked before body read. For existing
  operations, exact owner and persisted destination/participation are checked
  before read too. A new Begin reveals its destination in its bounded JSON;
  destination gates then run before any service admission/effect. Invocation
  operations require their exact existing proof thread; they cannot compose.
- Existing task-session/invocation validators and participant gates are reused.
  Every service checkpoint rechecks bearer, original proof, enrollment and
  destination. Recovery sessions cannot upload. The upload never consumes proof.
- Task operation owners store SHA-256 of the originally validated session ID in
  their session identity slot; invocation owners store the historical integer
  row ID. Neither raw credential is copied into the upload row. An ended task
  session or consumed invocation may only POST status for that exact persisted
  owner/operation; it returns capacity null and performs no fresh capacity or
  secret/source lookup. Participation still applies. Other calls refuse.
- `DaemonState.thread_file_request(org)` spans ingress and every joined native
  worker. `admit_body` precedes reading, including Content-Length validation,
  and spans chunk work/context retirement. Two bodies per daemon, one per org
  and operation; 429 is returned before reading even to a transmitting client.
- New-route requests also have a process-wide 32-request admission ceiling,
  taken before worker submission/body read and held through joined retirement.
  This bounds queued native calls and control JSON (at most 2 MiB total before
  parser overhead). Excess requests return the same non-admitted 429; ordinary
  thread reads retain their own path. This is not an installed capacity value.
- `service.body_progress(body)` is synchronous, off-loop RAM-only activity
  tracking for nonempty received frames. It revalidates and enforces the prior
  120-second byte gap before advancing activity. Empty frames, status, CPU work
  and completed exact replays never renew inactivity. Dropped partial ingress
  retains only RAM activity; restart already expires that phase. The fixed
  24-hour custody deadline never moves.
- Disconnect/cancel joins native work before returning body/org slots. Repeated
  task cancellation is shielded until the original worker returns. Ingress
  checks cancellation/shutdown at 100 ms intervals; daemon stop drains admitted
  requests before closing service/DB custody. Individual OS calls remain
  nonpreemptible.

Supported evidence commands (full/large runs use durable jobs):

```sh
uv run --frozen python scripts/test_thread_file_routes.py -v
uv run --frozen python scripts/test_thread_file_routes.py --qualify
uv run --frozen python scripts/generate_thread_file_api.py --write
uv run --frozen python scripts/generate_thread_file_api.py --check
uv run --frozen python scripts/generate_openapi_snapshot.py --write
uv run --frozen python scripts/generate_openapi_snapshot.py --check
```

The route script reuses B1's isolated HOME/runtime/port/real lifetime lock and
real create_app lifespan, adding a Uvicorn TCP listener. No live path fallback,
provider or installed configuration is used. It observes ordinary actors/replay,
strict/early refusals, authority loss, two-org body overlap/read availability,
check/store/finalize cancellation, disconnect and shutdown. Synthetic encrypted
secrets straddle both sides of the 2 MiB boundary with filesystem/DB census.
Logical service clocks cover advancing byte activity; the full script also
observes the actual 120-second byte-inactivity timeout over HTTP. Request-task
cancellation additionally drives the shipping handler directly.
`--qualify` uses a separate server process, actually writes 0/1/999999999/1000000000
bytes through both HTTP passes to Ready, independently reads/hashes disk bytes,
and sends an unknown-size 1000000001-byte check pass to its exact refusal. It
samples server RSS/PSS every 100 ms and per-size tracemalloc peaks. These are
maker measurements, not independent QA or the complete mixed-load 192 MiB
qualification. No connector, send/bind, Web UI or activation claim follows.

T05's complete snapshot/key-state cross, T10 crash windows, T11 deletion safety,
and T12/T13 accounting/disk fault cross remain owned by the retained service,
recovery, binding, capacity and lifecycle scripts above. B2 adds HTTP seam risk
coverage rather than duplicate filesystem crash campaigns. Generated TypeScript
wire types/route descriptors are in `web/src/lib/api/threadFiles.generated.ts`;
P8 owns browser upload orchestration and UI, B3 connector forwarding, P6 CLI.

### CLI client (P6)

`cli/client/thread_files.py` consumes the closed P4 wire protocol and P5
`file_commit` seam; it adds no daemon settings or server behavior. Private
`threads compose/reply/send --attach` first preflight all file sizes and discover
capabilities with the original actor proof. Enabled/configured daemons use P4
for every attached private file, including small/empty files. Old daemons
(capabilities 404/405), disabled or unconfigured daemons retain the legacy
≤10 MiB path and refuse larger files. `--shared` bypasses capability discovery
and keeps the existing ≤10 MiB Shared Artifacts path, with no private-to-shared
fallback. At most five refs (existing refs plus new operations) may be sent.

Each invocation generates one draft UUID and one stable send UUID. Each source
gets its own operation UUID, a complete checking pass with incremental SHA-256,
EndCheck, and a storing pass after rewinding the same regular-file descriptor,
with an independent count/hash and fstat identity/size/mtime checks. Read buffers
are bounded by 2 MiB, independent of source size. Both counts/hashes must
match before finalize; local failures attempt cancellation of this invocation's
operations. Source changes can also be refused earlier by the server's immutable
chunk manifest. Progress names `checking`/`storing` and bytes, Finalizing, Ready,
Sending and Sent on stderr. JSON results/recovery UUIDs go to stdout only;
proofs and response bodies are never diagnostic text. Connect timeout is 10
seconds and read/write inactivity is 120 seconds, with no short transfer-wide
timeout. Server checkpoints retain the original proof/custody deadlines.

Positive non-admission 429 `upload_busy` honors numeric Retry-After (up to
30 seconds), with three retries. Longer/invalid delays stop for an explicit later
retry. A transport failure, malformed success receipt or 5xx reconciles the
original operation. A chunk may replay once only when status confirms the same
phase and preceding index; the replay uses identical retained bytes. An already
applied chunk continues from its receipt. Unconfirmed control effects stop for
status rather than replaying. After Ready, exactly one JSON send carries all
operation IDs in `file_commit`. An uncertain send checks every original
operation and the original send ID, with no automatic resend. `committed`
prints the immutable send status as success; `failed` exits 3; unresolved states
exit 5. No state inferred only from 100% transfer claims a sent message.

`threads attachments upload --file PATH --from-file FILE` accepts Control plus
Destination and prints Ready JSON; it does not send. `attachments status UUID`,
`attachments cancel UUID` and `threads message-status UUID` (`send-status` alias) accept Control via
`--from-file`, or `--agent founder`. Status reads never grant fresh authority.
Upload SIGINT attempts cancellation, reports each confirmed terminal state or
unknown result, and exits 130 only when cancellation is confirmed; otherwise 5.
Other upload failures also attempt cancellation. If any original operation remains
held, cancelling or unknown, both `--attach` and standalone upload exit 5 with
original IDs and a Check status command. The original failure exit is retained
only after confirmed cleanup or positive non-admission.
Send SIGINT first reconciles the original send; if it cannot confirm commit,
it attempts cancellation and reports uncertainty. A delayed send may still
commit after cancellation; cancellation alone never proves it failed.

`attachments get` uses the server's Content-Length and `"sha256-…"` ETag
representation identity, a 64 KiB raw response iterator and a same-directory
temporary file. Only exact count/hash, successful flush/fsync and atomic replace
produce Saved. Partial/mismatched files are unlinked and existing output survives
failure. Three retries handle read busy 429/503 and transport interruption,
starting from zero each time. New daemons accept proof headers even with uploads
off; a daemon lacking capabilities retains the legacy invocation-read query
carrier. No new operation proof is placed in a URL. Error body reads are bounded
to 64 KiB. Transfer exits and stdout/stderr are documented in `threads --help`
and the manual; standalone status/cancel success means the JSON must be read,
not that its state is Ready/committed/cancelled.

Focused CLI evidence (outside retired suites; `--http` uses a durable job):

```sh
uv run --frozen python cli/tests/thread_files_cases.py
uv run --frozen python cli/tests/thread_files_cases.py --http
```

The HTTP selection reuses P4's disposable lifetime-locked TCP fixture, synthetic
principals, explicit fixture capacity and isolated HOME/runtime/port. It writes
and counts a real 1 GB source, runs real CLI processes under `/usr/bin/time -v`,
compares download bytes/SHA-256, asserts message count and no Shared Artifacts,
checks +1 preflight/server 413, off/unconfigured paths, post-COMMIT 5xx/status
and corrupt-download cleanup. It stops the fixture and deletes source/download
in `finally`. It is maker evidence; root combined QA and mixed-load memory
qualification remain separate.

## P5-A publication seam

`ThreadMessageOperations` in `runtime/infrastructure/thread_message_operations.py`
owns explicit additive send/bind installation, send serialization, frozen-source
scan, durable intents and atomic receipt publication. `reference_check_for` installs
it during org initialization; startup settles send intents before upload recovery,
expiry or usage refresh. No GET/status installs or publishes anything.

A later org attach has no startup recovery proof. It may read an empty send
journal and retain the existing upload lifecycle behavior; an unfinished
checking/committing send instead defers the pass and new file sends until a
proven startup can settle it. This read never settles a send or borrows the
original startup proof. The reference checker remains installed with uploads off,
without triggering inventory.

P5-B's single joinable seam is `owner.publication(service,
materializations=((usage_id, FileAllocation), ...))`: reserve before writing,
retain the returned `LegacyWriterCustody`, and place message, private rows,
refs and delivery writes inside the yielded connection. The context takes
capacity fence → DB lock → BEGIN IMMEDIATE, materializes each original
reservation, and commits once. No scan/hash/fsync belongs inside it. P5-A Ready
operations are already accounted and use `bound_in`, never another reservation.
P5-B routes legacy standalone uploads, founder/agent private multipart compose,
mixed shared/private compose and guest uploads through this same seam. Existing
private references (including guest post/reply/send) are already accounted and
never reserve again. Shared uploads retain their separate artifact accounting.

The attachment DB owner reserves before creating directories/files, retains the
original fallback custody through the joined worker and COMMIT, and uses existing
`compose_private` custody receipts with a `p5_legacy` metadata marker. These are
file custody records, not legacy send-idempotency receipts. Numeric attachment
and compose ID allocation includes pending private receipts. Files have one
exclusive name, are completely written/fsynced before the row becomes visible,
and a zero-byte create allocation records the owned inode before content writes.
Configured legacy writers probe `capacity.check_write` before content writes
and again at finalize, outside publication/DB locks; unconfigured writers skip
these probes. Final allocations materialize in the same transaction as
private/message, reference, delivery and audit rows. No file hash, write or fsync runs inside
message publication. Guest source consumption follows successful publication.

Proven cold-start send settlement also settles pending P5-B custody in bounded
slices before upload recovery/inventory. A recorded exact inode without private
or message references is removed and fsynced before reservation release. ENOENT
also requires a successful sync of the verified surviving parent outside the
publication transaction; failed or ambiguous sync leaves the usage counted and
the custody journal pending. A reservation interrupted before its custody INSERT cannot have created a file.
Committed rows/files are preserved even when COMMIT raised after taking effect.
The narrow create-before-inode-receipt crash window, replacement/link/reference
uncertainty or failed removal stays held and counted, with an uncertain custody
receipt; recovery never guesses ownership or discounts bytes. No automatic
retry, delivery or legacy send replay is added. Ordinary unconfigured uploads
still work, without a reservation row or materialization.

Ended-seat cleanup selects accounting from each file's own completed legacy
allocation, never an unrelated org allocation. It journals accounted private-row
retirement before removal, then releases the exact completed usage only after
durable absence. The existing
`compose_private` custody record uses `p5_guest_cleanup` (not `p5_legacy`) so the
ended-seat sweep owns its retries, including an absent file after failed sync.
Posted references remain retained. Cleanup drops only post-commit inherited DB
custody before taking capacity fence → DB lock; no fsync occurs in publication.
Historical unaccounted rows retain ENOENT-tolerant cleanup, including rollback
residue whose file is already gone; they cannot strand the seat's other files,
rows or transit folder. A missing inode never identifies an allocation to release.

Supported focused commands (long selections use durable jobs):

```sh
uv run --frozen python scripts/test_thread_message_operations.py -v
uv run --frozen python scripts/test_thread_message_operations.py --crashes
uv run --frozen python scripts/test_thread_message_operations.py --http
uv run --frozen python scripts/test_thread_message_operations.py --qualify
uv run --frozen python scripts/test_thread_legacy_publication.py -v
```

P5-A also extracts the existing return-proof preparation into
`service.begin_unpin(operation_id, send_id) -> UnpinPreparation` and
`service.step_unpin(work, max_seconds=1.0, max_bytes=2097152) -> UnpinProof | None`.
Keep the cursor and call `work.close()` once when done. Hash progress survives
between startup slices in RAM. Each slice permits one bounded read, then yields
at its cooperative time/byte budget; individual OS calls remain nonpreemptible.
Only a complete verified hash can yield the existing issuer-bound proof.
`prepare_unpin` retains its original blocking digest/close behavior, and
`unpin_in` retains every existing revision/stat/issuer predicate. This is a
send-return owner extraction under EM ruling 2, with no upload/guest conversion.
