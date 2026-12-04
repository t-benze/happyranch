# Private thread upload custody

Status: **P4 PR A foundation checkpoint; incomplete, not ready for integration**.
The approved [large attachment spec](../../specs/2026-12-04-large-thread-attachments.md)
remains the contract. HTTP routes, raw-body ingress, connector and API mirrors
arrive in PR B. No new upload endpoint or usable begin-to-Ready service exists in
this checkpoint. Existing 10 MiB writers retain their behavior. Large uploads
remain off; no capacity, warning, floor or retention value is provisioned.

## Implemented owner and callable components

`runtime/infrastructure/thread_file_operations.py` owns these foundations. Every
call is synchronous worker work; the HTTP adapter must keep snapshot/keyring
access, matching, hashing and SQLite work off the event loop. These components
do not provide request admission slots or worker cancellation management yet.

| Callable | Contract |
| --- | --- |
| `UploadConfiguration.from_mapping(raw: object) -> UploadConfiguration` | Closed strict model for exactly `private_thread_storage`, `private_thread_free_disk_floor_bytes`, `large_thread_uploads_enabled`; invalid input raises content-free `capacity_unconfigured`. No coercion of strings/Booleans to integers. |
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
**No accounting service consumes these records yet.**

The declared state vocabulary is the required protocol, not an implemented
state-machine claim: `checking → storing → finalizing → ready → bound`;
`cancelling` drains owned work, `failed`/`cancelled`/`expired` are terminal,
and `held` retains uncertain custody and accounting. The implementation still
needs durable CAS transitions, 120-second byte inactivity and 24-hour custody,
which status must never renew. Pins and bound transitions are not callable yet.

## Custody and crash requirements still to implement

After clean admission, stage only at
`<org>/threads/.upload-staging/<operation_uuid>/`, with generated names,
0700/0600, descriptor-relative no-follow regular single-link identity and
same-device publication. Refuse memory-backed filesystems before any byte write;
never use TMPDIR. Durable create intent precedes create, inode receipt follows.
Verify each complete pass-2 chunk before writing; verify whole length/hash again,
fsync file/directories, rename atomically, then COMMIT Ready metadata. Finish all
identity-changing work before P1 can read the eventual bound file.

| Crash window | Required upload recovery; not implemented in this checkpoint |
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

## Capacity and downstream interface gaps

The configuration model contains no numeric defaults. A valid limit/floor is
positive; warning is 0..limit; policy is `refuse_all_new_files` or
`refuse_files_over_10_mib`. It is not wired to live config or activation.
The reserve/materialize/release service, daemon filesystem fence/floor, inode
checks, statvfs checks, held accounting and bounded persisted inventory are
**not implemented**. P5 must not wire legacy or guest writers to the table alone.
Inventory must include historical private files and count once by proven
identity, stopping at 100,000 entries or 60 seconds per epoch, with an incomplete
or unsafe epoch returning `usage_unavailable`, never zero.

There is no stable PR B begin/check/store/finalize/cancel/status/recovery API yet,
including the ended-session/consumed-invocation receipt exception. There is no
P5 pin/unpin/bound callable or caller-owned transaction capacity API yet. P6/P8
must continue treating capability absence as unavailable, retain drafts/Ready
custody, and wait for the completed domain plus PR B wire contract. These gaps
are required remaining P4 PR A work, not delegated to PR B or P5.

The [bounded model](../../specs/formal/thread-files/README.md) explores required
upload/cancel/expiry/crash safety, with actual TLC results and negative witnesses.
It does not qualify the missing production lifecycle/capacity implementation.

Fail-closed choices where the spec is silent: reject unexpected objects attached
to either owned table; preserve exact SQL constraint/index tokens rather than
repair mismatches; include explicit chunk lengths in the compact manifest; scan
both supplied MIME and the normalized/extension-derived MIME independently.
Non-protocol writers may own a usage key without inventing an upload operation.
No capacity value, retention policy or activation choice follows.
