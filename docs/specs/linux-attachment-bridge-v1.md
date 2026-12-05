# Linux native attachment bridge v1 (P2-A / P2-B)

This is the implemented Linux Save interface beside the [Main bridge contract](2026-11-17-web-native-bridge.md).
The [large attachment contract](2026-12-04-large-thread-attachments.md) owns the wire protocol.
P2-A supplies Save; P2-B adds the separately gated native player described below.
Neither has a shipping web caller. `AppScheme(..., attachment_save=True)` is an explicit native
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
and the validated `total` / `etag` properties. Optional `expected=(sizeBytes,strongETag)`
sends If-Range from the first request and verifies that first representation before
exposing bytes; expected identity never populates the validated properties itself.
Media uses this for registration and replacement readers after cancelled seeks;
Save supplies no expectation and retains its existing first-206 behavior.
Construction pins the target's transport epoch,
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

## Media v1 — opt-in native GStreamer player

`AppScheme(..., attachment_media=True)` is separate from Save, defaults false,
and is enabled by no shipping launcher. Pack `scheme.container` (the default
is still the webview); enabled containers are a `Gtk.Overlay` with the native
video above Main. No new origin, listener, resource route, frame permission,
credential or byte-bearing JS field is introduced. P8/P9 own the web controls.
P3 should copy the ownership, ordering and closed schema below using Mac APIs.

Enabled `app.status` includes exactly
`attachment_media:{version:1,available:boolean,reason:null|"bindingsMissing"|"typelibMissing"|"elementsMissing"}`.
Disabled status omits it and every media command returns `unsupportedCommand`.
Gst is imported only when the enabled status/register path is used. Essential
missing elements make the complete capability unavailable; partial codec
support is not advertised. An available capability does not guarantee an audio
server: a runtime output failure ends that registration as `unavailable`.

All calls use the existing `happyranchConnection.call(name, JSON.stringify(args))`.
The result is a JSON string. The named-world/Main admission and 3,072-byte
argument limit are the Save rules above. Duplicate keys, extra/missing fields,
nonfinite numbers, invalid Unicode, JSON depth over 16, Boolean-as-number and
unknown versions are refused. Media alone permits finite fractional numeric
fields for time, volume and CSS coordinates. Existing non-media parsers do not
change. Every argument object has exactly the fields in its row:

| Command | Arguments in addition to `version:1` | Result |
| --- | --- | --- |
| `attachment.media.register` | `path:string, sizeBytes:integer, expectedETag:string|null, targetGeneration:string` | State below, with a new opaque handle; intent is paused, never autoplay |
| `attachment.media.play` | `handle:string` | State after accepting playing intent; at natural end this requests replay from zero |
| `attachment.media.pause` | `handle:string` | State after accepting paused intent, including during a seek |
| `attachment.media.seek` | `handle:string, seconds:number, seekSequence:integer` | State after accepting the newest sequence; older/equal sequence is ignored |
| `attachment.media.volume` | `handle:string, level:number, muted:boolean` | State; level is 0–1 inclusive, independent of mute; works before Play |
| `attachment.media.surface` | `handle:string, x:number, y:number, width:number, height:number, visible:boolean` | State; placement/hide only, no playback mutation |
| `attachment.media.retire` | `handle:string` | `{version:1,handle,retired:true}`; cancellation requested, not completed cleanup |
| `attachment.media.state` subscription | `happyranchConnection.on(name, raw => ...)` | State below; unsubscribe does not retire the player |

`path` has the exact private attachment syntax specified for Save. `sizeBytes`
is 0–1,000,000,000 and must match the first validated representation.
`expectedETag` is required but nullable. A non-null value must be the exact
strong `"sha256-<64 lowercase hex>"` ETag. Native pins the first validated ETag
when null and verifies that identity across decoder seeks. No HEAD is issued.
`targetGeneration` must match native status. The handle is 32 opaque lowercase
hex characters, bound to this webview, Main document and target generation.
Handles are never valid in another window or after an ownership change.

One registration is admitted **process-wide**, including its retiring worker.
Further registration returns `busy` until the old reader and pipeline have
stopped. An ended/failed registration may be replaced once cleanup completes.
The one state subscription survives explicit retirement and a committed target
replacement in the same Main document; document retirement removes it. Explicit
retirement remembers up to 64 retired handles in an unordered set in the admitted
document; eviction at capacity is arbitrary. Repeated retire is idempotent for
retained handles. Other stale or
foreign handles return `stateChanged`. A pending retirement cannot consume a
later player's slot or timer.

Each control result and event is exactly:

```text
{version:1, handle:string, sequence:integer, intent:"paused"|"playing",
 preparing:boolean, buffering:boolean, seeking:boolean,
 seekSequence:integer|null, time:number, duration:number|null,
 seekable:boolean, video:null|{width:integer,height:integer},
 ended:boolean, error:null|"unsupported"|"unavailable"|"busy"|"access"|
 "sourceChanged"|"connection"|"internal", level:number, muted:boolean}
```

Time/duration/seek are seconds. `sequence` increases per handle; consumers drop
older observations. State delivery coalesces to one pending native-to-WebKit
call, with the latest snapshot sent after completion. Registration/control
results are authoritative even before a subscription event arrives. Controls
acknowledge intent acceptance; native state changes run asynchronously. Intent
is never inferred from buffering, seeking, EOS or an asynchronous completion.
Pause during a seek wins; completing that seek cannot resume playback.
An accepted newer explicit seek supersedes an earlier pending EOS replay,
including when Play, Seek and Pause are accepted before worker consumption.
`seekSequence` is a caller's monotonically increasing safe integer 0–2^53−1.
Seconds are 0–1,000,000,000, clamped to known duration. Unknown duration or a
non-seekable stream refuses Seek with `unavailable`, reason `seekUnavailable`;
the web viewer must disable its Seek control until both are available.

Admission errors retain `{code,effect:"none",recovery}`: `invalidRequest`,
`unsupportedCommand`, `stateChanged` (`refresh`), `busy` (`explicitRetry`) and
`unavailable` (`none`, with one of the status reasons). Unavailable Seek uses
`explicitRetry` and its closed `seekUnavailable` reason. Runtime errors are
only the closed state category above; upstream diagnostics, addresses, byte
contents and credentials never cross the bridge. Errors close the pipeline;
Download remains the web fallback for unsupported/unavailable media.

Changed ETag/size or a 200 response to a nonempty range reports `sourceChanged`.
A received 206 with an incomplete body also reports `sourceChanged`. If a
connector instead detects the truncated upstream body while collecting it and
closes before forwarding a response, the native reader observes a lost
connection and reports `connection`; it cannot infer source identity from
headers it never received. The controlled connector's collecting forwarder
exercises this latter path. Both categories stop the player without splicing
bytes or automatically retrying playback.

Surface coordinates are relative to the **webview viewport** in CSS pixels,
not document coordinates. P9 sends a fresh viewport rectangle after scroll or
layout changes and hides it when its viewer is hidden. x/y are −32,768–32,768;
width/height are 0–32,768. Native applies WebKit zoom in GTK logical coordinates;
GDK applies device scale once. Native clips to the current webview allocation
and reacts to zoom, scale, resize and hide. A paused frame reappears after show
or remap without requiring a new frame. Video is aspect-fit and centered, with
displayed copies capped at 1920×1080. The overlay takes no keyboard focus
and passes pointer events through to Main's controls. Audio-only streams need
no visible surface. Placement never changes playing intent.

### Native graph, bounds and retirement

Only `appsrc` random-access reads feed the graph: `RangeReader(target,path,
current=owner_predicate,owner_lock=target_lock)`. One read is active per player,
using the same four process-wide slots as Save. No URL/file/network source,
playbin/decodebin, subtitle autoplugging or codec installer is used. Explicit
containers/parsers are `wavparse`, `mpegaudioparse`, `matroskademux`, `qtdemux`;
explicit decoders are `mpg123audiodec`, `opusdec`, `vp8dec`, `vp9dec`, plus raw
PCM from WAV. Real output is `pulsesink` and `gdkpixbufsink` → GTK Image.
Other tracks (including subtitles), multiple tracks of one kind and video over
1920×1080 fail unsupported. H.264/AAC is deliberately unsupported here, not
silently discarded. PCM accepts U8, S16LE, S24LE, S32LE, F32LE and F64LE;
audio rate is at most 192kHz and channels at most eight. Explicit raw capsfilters
keep decoded output within those same geometry/rate/channel limits.

Each decoder pull is fulfilled at its exact requested length (clamped only at
EOF), at most 2MiB. A preallocated Gst buffer is filled from one 64KiB reader
slice at a time; no 2MiB Python aggregation is retained. Small typefinder pulls
and a cumulative 8MiB preparing-read limit bound initial metadata. Appsrc has
a 64KiB queue threshold with blocking backpressure. Each of at most two
compressed queues has a one-buffer/64KiB threshold; input packets over 512KiB
are refused before queue admission. Accounting includes threshold overshoot,
a blocked input packet, queued appsrc bytes, the filling buffer and three
64KiB transfer/copy pieces, with a hard 8MiB refusal. Parser/decoder internals,
raw frames, GTK copies and OS allocations require separate measurement; the
counter alone does not prove their memory plateau. Pixbuf rendering can hold
one sink frame, a sampled prior frame, a displayed scaled frame and a transient
replacement, bounded by the dimensions above, with no Python frame queue.
Both sinks use one fixed monotonic Gst system clock, so an output-server clock
replacement does not own the pipeline clock. MP3 seeks use FLUSH|KEY_UNIT;
ACCURATE is forbidden because it scans the prefix.

Navigation/reload, web-process end, load failure, committed target switch,
local service replacement for a local player, explicit retire and app close
cancel the reader **before** waking the control worker. The worker takes Gst
to NULL, releases its graph and returns the player slot without any subsequent
GTK callback. GTK never joins that worker or sets a pipeline to NULL. Widgets
are detached on GTK, synchronously when close already runs there. Remote
players survive unrelated local service changes. The worker also replaces the
reader before entering Gst's synchronous seek, which can wait for an active
streaming pull; cancellation cannot wait for the later seek-data callback.
A cached seek retains a usable pinned replacement even without that callback.
Decoder seek-data cancels
the obsolete reader before installing the next pinned reader; an epoch drops
late read completions before another request or push. Retired state delivery
is cancelled, and old timers cannot render or emit for a replacement player.

This capability remains gated. The release handbook distinguishes the executed
real-connector format, retirement/fault, PCM memory and cycle cases from remaining
acceptance, including native resource attribution, large video decoder memory,
physical input/scale qualification. Founder THR-413 seq45 approved adding only
`gir1.2-gstreamer-1.0` to the .deb dependencies. Base/good plugins arrive through
the WebKit dependency; no gtk3 sink package is added. Missing GI bindings still
report media unavailable with Download as the web fallback. Shipping activation
remains reserved for the root after combined QA.

## Header contract gap

The approved wire tables name `X-HappyRanch-File-Proof` and `If-Range`, and put operation UUIDs
in paths. They name no idempotency header despite the shell paragraph mentioning one. P2-A
does not invent it. P4/P5/root must identify an exact additional header and owning routes if
one is intended. Proof passes on GET private attachment/capabilities and PUT check/store only;
If-Range passes on GET private attachment only. Connection-nominated fields remain stripped.
Selected-target/request-ID admission, native authority and CSP stay unchanged. Connector
upload routes are still owned by P4/P5; transport passthrough does not admit them remotely.
