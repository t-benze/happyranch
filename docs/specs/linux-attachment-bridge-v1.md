# Linux native attachment Save bridge v1 (P2-A)

This is the implemented Linux Save interface beside the [Main bridge contract](2026-11-17-web-native-bridge.md).
The [large attachment contract](2026-12-04-large-thread-attachments.md) owns the wire protocol.
P2-A has no web caller or player. `AppScheme(..., attachment_save=True)` is an explicit native
capability gate, default false; the shipping launcher does not enable it. Only an enabled shell
adds `attachment_save_version: 1` to its existing v2 status. Disabled calls return the existing
`unsupportedCommand` error without opening a dialog, allocating a file or dialing a target.

Calls use the existing `happyranchConnection.call(command, JSON-string)` facade and named-world
admission. No additional handler, public origin, frame permission or resource scheme is added.
Duplicate JSON keys, extra/missing fields, wrong types and unsupported versions are refused.

| Command / event | Exact v1 JSON shape |
| --- | --- |
| `attachment.save` | `{version:1, requestId, targetGeneration, path, name, sizeBytes}` |
| `attachment.cancelSave` | `{version:1, requestId}`; resolves `{version:1}` after requesting cancellation |
| `attachment.saveProgress` subscription | `{version:1, requestId, bytes, total}`; confirmed bytes written, coalesced to one queued native update |
| `attachment.save` terminal promise | `{version:1, requestId, result:"saved"|"cancelled"|"failed", code:null|string, bytes, total:null|integer}` |

`requestId` is a lower-case UUID, unique per admitted document; at most one Save is active and
256 IDs are remembered until retirement. `targetGeneration` must equal the existing native
status generation. `path` is the exact relative private thread attachment path, with no query,
origin, fragment or escapes: `/api/v1/orgs/{slug}/threads/{thread_id}/attachments/{attachment_id}`.
Components use ASCII letters, digits, `_` or `-`. The native founder shell appends its existing
`agent=founder` selection and injects local bearer or remote device authority itself.
`name` is a 1–200 character suggestion, never a path; separators/control characters are replaced,
leading/trailing dots removed and the UTF-8 suggestion bounded to 200 bytes. Only the GTK chooser
selects a destination. `sizeBytes` is an integer 0–1,000,000,000; zero selects the explicit empty
GET, otherwise the first validated 206 supplies the authoritative size. No server metadata
chooses a filesystem path. No bytes, credential, remote address or filesystem path crosses JS.

The start promise stays pending through the dialog and transfer, then resolves exactly once.
Cancel's reply acknowledges the request, not completed cleanup; wait for the start's terminal
result. Validation/admission failures use the existing bridge rejection envelope with closed
`invalidRequest`, `unsupportedCommand`, `busy` or `stateChanged` codes. Progress can be
unsubscribed without stopping a Save. No separate terminal event races the start promise.

Terminal codes are closed: `cancelled`, `targetChanged`, `documentChanged`, `appClosed`,
`ownerChanged`, `busy`, `connectionUnsuitable`, `authenticationRequired`, `accessDenied`,
`notFound`, `rangeNotSatisfiable`, `invalidRequest`, `invalidResponse`, `sourceChanged`,
`incompleteBody`, `connectionLost`, `destinationChanged`, `diskFull`, `saveFailed`,
`saveUncertain`, `cleanupUncertain`, `filesystemUnsupported`; successful Save alone has null
code. `busy` means four attempts or 15 seconds exhausted; `connectionUnsuitable` means the
connector's fixed 502 and must not loop. `filesystemUnsupported` means this Save's own empty sibling probes could not
exercise both Linux renameat2 NOREPLACE and EXCHANGE before the first GET; there is no overwrite fallback.
Probe disposal uses the same ownership helper, so unsupported NOREPLACE can leave empty
random siblings rather than risk deleting an uncertain entry. A post-swap directory-sync
failure is `saveUncertain` even when the verified final inode is visible: durability is unknown.
`destinationChanged` means publication was refused or a verified rollback restored the
concurrently changed destination. `cleanupUncertain` preserves an unproven entry at its old
or random quarantine name. A second replacement during rollback is `saveUncertain`; every
remaining entry is kept and no deletion follows that ambiguous exchange.

## Ownership and ending a Save

Closing a viewer, unsubscribing progress or cancelling a candidate target does not stop Save.
Before publishing, explicit Save cancel, committed target replacement (including disconnect/
local service replacement), document navigation/reload/integrity retirement, web-process
termination, document load failure, or app/view close ends it. Access/source/network/disk/
validation failure also ends it. Target replacement never changes the reader's captured target or replays it.
The same still-admitted Main document receives its one terminal target-change result, with no
retired progress. Navigation and close discard old-document callbacks; the existing pagehide
bridge rejection reports retirement, never successful Save. A non-daemon native worker must
finish publication or owned partial cleanup during process shutdown; the GTK window never joins it.

GTK's built-in overwrite confirmation is disabled. ACCEPT leaves the chooser open and
inactive while a worker opens the chosen folder once and snapshots the final name relative
to that handle, without following the final entry. A free name needs no consent; a regular
file requires our English/Chinese native replacement question, with the literal filename as
plain text and Keep existing file as the default. Only that earlier snapshot is consented.
Declining closes the snapshot and returns to the chooser; another selection takes a fresh
snapshot. Directories, links and devices at the final name are refused. No attachment GET,
partial or capability-probe file exists before the consent decision is settled.

The chosen folder may itself be reached through a symlink (for example linked Downloads).
It is followed once at snapshot admission, then the same open folder is used through final
publication, including when that folder is renamed or moved. Save follows that folder; it
does not reopen the former path or write into a replacement directory at that path.

Cancel/target replacement/local service replacement/document retirement/app close ends the
chooser, snapshot and question states. A slow snapshot does not block GTK or a later Save
after cancellation. Its late result is ignored and its handle closed by its original worker;
GTK never closes folder handles, waits for workers or performs filesystem/network work.
Retirement cancels the reader and signals its current decision event under target_lock,
before queuing the live-loop dialog dismissal. Closing the scheme and quitting GTK in
the same callback therefore releases a waiting question worker without another GTK
dispatch. If a selection stores a newer event after retirement, the worker's next
reader check observes cancellation before it can wait; a blocked snapshot does the same
when it returns, closing its folder on that worker even after GTK has stopped.
All filesystem/network work runs outside target_lock and other locks GTK synchronously
acquires. After validated writes/hash/file fsync, `begin_publish()` checks ownership/cancel
and enters publishing under target_lock, then releases it before any rename or directory
fsync. If cancellation wins, no publication occurs. If publishing wins, later cancellation
leaves the disk outcome to the worker; retirement can still suppress obsolete callbacks.

After the last write/count/hash check and file fsync, ownership is the descriptor's completed
state: device, inode, type/mode, size and mtime. The pre-sync completed state is also retained
on a failing sync, so cleanup never adopts an edit during fsync. Every later publication,
rollback and cleanup check uses that full identity. While downloading, cleanup may still
use inode ownership because our own writes change size/mtime. ctime is excluded because
rename changes it. For a free snapshot, NOREPLACE preserves any later arrival and returns
`destinationChanged`. For a consented file, EXCHANGE preserves the displaced entry; final
completed identity and displaced snapshot must both match before disposal. Mismatch swaps
back and verifies both sides. A changed completed inode is someone else's edit:
`saveUncertain`, never Saved or deleted. Leave it in place when detected before rollback;
if edited during rollback, preserve it at whichever name now holds it. An edit detected
before displaced disposal keeps both files, possibly under a fresh random name.

Cleanup/disposal moves an entry to a fresh 128-bit random name with NOREPLACE, verifies
identity there, then unlinks; mismatch returns it only with NOREPLACE or preserves it if
the original name is occupied. Saved requires the full completed identity immediately
after publication and as the final check after directory fsync. A sync/error/ambiguous
rollback never certifies Saved; remaining entries are preserved.

Accepted limits: a same-user process replacing or editing an entry under one of our fresh
random names between its check and unlink; an edit deliberately restoring the same size
and mtime; a program continuing to write through an open descriptor to the old consented
file after replacement; and any change after the final check. No mechanism for these limits
is implemented and no stronger protection is claimed.

## Reusable reader for P2-B and parity for P3

`attachment_transfer.RangeReader(target, path, current=predicate, owner_lock=target_lock)`
provides `read(offset, size=2097152) -> bytearray`, `read_empty()`, `cancel(reason)`, `check()`,
and the validated `total` / `etag` properties. Construction pins the target's transport epoch,
local endpoint and remote session object, including before the first slice. Reset/readiness
changes retire the epoch; endpoint or session replacement fails closed even without an owner
callback. Local service interruption retires only Saves targeting that local daemon, including
open choosers, under the ordinary transfer cancellation lock before reset/port mutation.
Remote Saves survive unrelated local restarts. Remote ClientSession is single-use: helper,
peer and credential are fixed at launch and stop seals dial/credential admission; reconnect
creates a new session/target. Local 401 clears cached bearer admission for the same service
instance and returns authenticationRequired without replay; service replacement resets epoch.
Offsets are random; size is 1–2,097,152.
One call per reader may run at a time. Four read slots are shared process-wide, including
across reconstructed modules/views. Returned slices are not cached: consumers must release a
slice before requesting the next and must include their own queues/copies in the 8 MiB budget.
The reader itself holds one <=2 MiB bytearray and bounded <=64 KiB network pieces; Save adds
only memoryviews/hash state. Player queues remain P2-B's responsibility.

Every GET authenticates through the selected target. The first complete 206 fixes total and
the exact strong SHA-256 ETag; later requests send If-Range. Require exact start/clamped end,
total, Content-Length and actual bytes, identity encoding and EOF. Reject weak/missing ETag,
200 for a nonempty read, changed identity, short/extra bodies and unsupported framing. No HEAD.
Known-empty files use a separate authenticated 200/zero/strong-ETag GET; 416 is not retried or
reinterpreted as empty. Header waits allow 120 seconds for the initial whole-file hash; cancel
and owner retirement interrupt headers/body at a 20 ms watcher interval. Each response/slot
closes before the next request or retry.

The remote attachment parser accepts repeated identical `Connection: close` fields emitted
by the current connector. Conflicting Connection fields, duplicate Content-Length/framing or
representation headers (ETag, Content-Range, Content-Encoding) remain invalid. This exception
applies only to exact private attachment GETs; ordinary response parsing is unchanged.

Only exact 429 `attachment_stream_busy` with Retry-After 1 and 503 `attachment_reads_busy`
retry, one second apart, at most four attempts. Retry admission/bootstrap, connect, send,
headers, body and backoff share one absolute 15-second deadline from the original read. Expiry returns busy and forbids a later dial/send;
header waits use only the remaining time. Both initial and retry watchers keep observing until
the attempt ends, including before a socket exists; cancellation interrupts blocked bootstrap.
The initial request retains its separate 120-second first-hash allowance; a busy answer arriving after the retry deadline returns busy immediately.
401/403/404/416 and 502 `attachment_response_too_large` do not retry. Native slot exhaustion
returns busy immediately. General remote response cap remains 128 MiB and SSE is unchanged;
large Save consists of many independent <=2 MiB responses.

P3 should copy these response/identity/empty/error rules, target/document ownership, sequential
validated writes, ownership-proven partial cleanup, native chooser consent, count/hash checks,
file/directory fsync and atomic publication. macOS must use its native filesystem/transport
APIs and separately enforce the byte bound on its AsyncThrowingStream queues.

## Proposed media shape — P2-B will finalize

No following call is implemented or admitted in P2-A. Proposed registration takes v1 exact
source path, target/document context and expected ETag and returns an opaque native handle.
Proposed retire/play/pause/seek take that handle; seek adds a nonnegative time and sequence.
Proposed state includes handle, sequence, paused/playing/buffering/ended/error, time/duration
and a closed unsupported/busy/access/source/connection category. P2-B must finalize the types,
paused-seek ordering, GStreamer appsrc controls/rendering and capability advertisement; it must
feed that player through the reader above with one slice in flight per registration.

## Header contract gap

The approved wire tables name `X-HappyRanch-File-Proof` and `If-Range`, and put operation UUIDs
in paths. They name no idempotency header despite the shell paragraph mentioning one. P2-A
does not invent it. P4/P5/root must identify an exact additional header and owning routes if
one is intended. Proof passes on GET private attachment/capabilities and PUT check/store only;
If-Range passes on GET private attachment only. Connection-nominated fields remain stripped.
Selected-target/request-ID admission, native authority and CSP stay unchanged. Connector
upload routes are still owned by P4/P5; transport passthrough does not admit them remotely.
