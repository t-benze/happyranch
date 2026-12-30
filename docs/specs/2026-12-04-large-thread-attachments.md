# Large private thread attachments

## 2026-12-10 amendment — THR-413 seq71

This amendment supersedes historical default-off/configuration/activation text
below without rewriting the original rollout design. Large private uploads are
always on for every org, up to 1,000,000,000 bytes/file. The founder-reserved
built-in values are exactly: limit 50,000,000,000 bytes, warning 40,000,000,000,
policy `refuse_files_over_10_mib`, free-disk floor 10,000,000,000. No override
through environment, config, settings or API; no switch. Org init stops seeding
the old three keys. All existing values of `private_thread_storage`,
`private_thread_free_disk_floor_bytes`, `large_thread_uploads_enabled` (including
invalid/partial blocks and false) are ignored, harmless and may be removed by
an operator. Loads neither rewrite/strip them nor warn per load; settings saves
continue carrying unknown keys through.

EM B1–B6: each org service starts CLOSED on every load/attach/re-attach in this
process. Above 10 MiB/unknown-length Begin returns existing `usage_unavailable`
until proven send then upload recovery and a successful restarted inventory
started afterward complete. Old epochs never grant readiness. Unproven/failed
recovery retries on the normal tick and cannot open it. Small-file recovery-time
behavior, secret/content admission, disk and inode gates remain. Known-size
files at or below 10 MiB, including legacy multipart uploads, can reserve and
write before a fresh org's first aggregate epoch; their disk/inode reservations
remain enforced and usage/status does not report an unavailable epoch as zero.
This exception covers only absent/incomplete aggregate usage; custody and
existing epoch/root-identity validation failures still refuse small admission,
exact reservation replay and check_write.

An unrecorded custody result closes readiness. Count in-process native/body and
publication writers through actual drain, then require a new `restart=True`
epoch; a pre-drain scan cannot qualify. Unprovable external drain stays closed
until next proven daemon-start recovery and fresh epoch. Later attaches retain
the existing no-borrowed-startup-proof rule. Capability flags stay true during
reconciliation; usage is unavailable, never healthy zero. No schema, storage,
retention, expiry or automatic deletion change. See the maintained upload
contract for implementation and wire-compatibility details.


Status: **implementation merged on `task/TASK-20531-integration` through `511febdf0`,
not merged to main or released; large admission default-off**. Mac P3 is not yet delivered.
Owner: Engineering, THR-413, current root TASK-20814 (original TASK-20531);
design TASK-20532, corrections TASK-20535/TASK-20538. Design source baseline:
`6e0829fffaae666207b141729745e36d7f379c8f` (fresh `origin/main`, 2026-12-04).

## Approved private capacity

THR-413 seq45 approved 50,000,000,000 bytes/org, warning at 40,000,000,000,
`refuse_files_over_10_mib` and no automatic deletion. P10 merged fresh-org seeding
with that policy, the spec-recommended 10,000,000,000-byte filesystem floor and
`large_thread_uploads_enabled=false`. The founder approved the low-disk behavior without
selecting a floor number. The total's 10,485,760-byte small-file exception does **not** bound
total growth and does not bypass the disk floor or inode gates. Existing orgs are not silently
seeded; explicit example policy is preserved. See [capacity policy and operations](../agent-guides/runtime-and-configuration.md#thread-upload-file-settings-p4-b1-p10).
Large admission stays off; live enablement, deployment and restart are not authorized by this
delivery. No backup/durability promise follows from a quota.

| Surface | Merged integration behavior / remaining support evidence |
| --- | --- |
| Daemon / capacity | P1/P1R/P4/P5/P10 merged; fresh-org policy seeded, configured-off small writers accounted, large admission default-off. |
| CLI (P6, #2046) | Two-pass private upload, streaming fetch and original-ID reconciliation merged; exit details below and in the [command manual](../manual/pages/04-reference/01-commands.md). |
| Web (P7/P8/P9/P11a, #2054) | Queue/viewer and per-tab recovery journal merged; 50-record admission bound without eviction, unsaved-custody refusal and no reissue of restored sends, as detailed below. |
| Linux shell (P2) | Transport/Save source merged; combined native/product qualification remains later evidence. |
| Mac shell (P3) | **NOT yet delivered**: [PR #2023](https://github.com/t-benze/happyranch/pull/2023) is open and unmerged. No Mac large-file support claim. |
| Safari / combined product | Qualification remains later evidence; source merges and scoped CLI/Chrome/Firefox receipts do not certify T01–T28. |

## Selected design and release boundary

Use sequential **2 MiB, two-pass whole-file admission**: scan all bytes under one secret
snapshot and remember chunk hashes in RAM; only after clean EOF accept the bytes again,
verifying each complete chunk before its first disk write. Finalize private staging, then
atomically bind at most five Ready files in the message transaction. Preserve the existing ≤10
MiB request paths and all shared, task and guest limits.

The founder approved inclusive **1,000,000,000 original bytes/file**, five per ordinary founder
browser/native/API or enrolled-agent CLI/API message (seq40 accepting seq38). New app selections
use the private thread store; existing shared references and explicit `--shared` keep their
generation/access/retention semantics. No migration, automatic sent-file deletion, cross-session
upload resume, new preview class, public URL, credential or dependency is authorized.

Browser delivery uses the existing trustworthy loopback origin (`127.0.0.1` or `localhost`);
remote access uses the native connector. Plain-HTTP LAN browsers are unsupported before and
after; if encountered the UI reports unavailable transport honestly. There is no HTTP topology
release gate or founder question.

Every intermediate main is releasable with `large_thread_uploads_enabled=false`. Admission also
requires valid founder-selected capacity and complete usage reconciliation. The off switch stops
new large operations, never status, reads, or binding already-Ready files under still-live
authority. Ship P1's reader floor first; rollback uses that floor or the off switch, never an
arbitrary old binary. Browser/native probes below qualify mechanisms only; product acceptance
remains required before activation.

## Sources and historical baseline behavior

Sources under product_lead's runtime `output/`: `TASK-20041/attachment-viewer-prd-v1.0.md`
(R1–R6/A01–A17), `TASK-20202/attachment-design-review-v1.0.md`,
`TASK-20240/attachment-design-review-v1.1.md`, `TASK-20292/attachment-design-review-v1.2.md`.
Founder seq40 supersedes their pending size/storage choice. U01–U20 retain the v1.2 mock's state
meanings. The untrusted design ZIP `THR-413-20261130T130157Z-happyranch-attachments-v1.2.zip`
was inspected without executing its JS; TASK-20532 records its hash/inventory.

Current contracts: [content admission](../agent-guides/org-secrets.md#content-admission),
[Shared Artifacts](../agent-guides/contracts/shared-artifacts.md), [web/CLI and native
transport](../agent-guides/web-and-cli.md), [test
policy](../agent-guides/contracts/ci-and-testing.md). The inventory below records the pinned
design baseline, not the merged integration behavior. Later sections retain required contracts;
the status/support table above distinguishes merged delivery from remaining qualification.

| Consumer / source at the pinned base | Current observation and consequence |
| --- | --- |
| `runtime/daemon/content_boundary.py:118` `MemoryMultipartParser` | At most five 10 MiB files in RAM before admission, no disk rollover. Raising its constant would create multi-GB RAM exposure. |
| `runtime/infrastructure/thread_scoped_attachment_store.py:13` | `put(bytes)` / `read()->bytes`, 10 MiB limit, same-directory temporary replace, no private aggregate quota. Guests import the same limit: separate limits before changing ordinary uploads. |
| `runtime/daemon/routes/threads.py:305` `_admit_message` | Each referenced file is read with a 10 MiB +1 cap, rechecked under command admission; send must change too. `get_thread_attachment:3346` reads a full file and returns `Response`; no Range. List/GET require bearer, explicit actor and invocation/participation for agents; upload currently checks bearer and participation without invocation. Do not describe upload as already having the stronger proof below. |
| `threads.py` compose/multipart, `runtime/infrastructure/db/threads.py:283` | Agent compose already supports private multipart in its composite transaction. `compose-as-agent` validates active task ownership/session, excluding recovery sessions. This does not solve pre-thread browser upload custody. |
| `web/src/features/threads/ThreadsPage.tsx:850`, `web/src/shared/threads/NewThreadDialog.tsx:181` | Ordinary founder selections call `artifactsApi.uploadArtifact`. `web/src/lib/api/artifacts.ts` buffers Blob; `features/threads/AttachmentViewer.tsx:138,294` creates media object URLs from a full Blob. |
| `runtime/daemon/auth.py`, `routes/auth.py`, `web/src/lib/api/client.ts` | Default bind is `127.0.0.1` (`runtime/config.py:85`); `GET /auth/bootstrap` rejects non-loopback peers with 403 `not_localhost` (`routes/auth.py:27–37`). Router uses bearer; bootstrap returns it to the loopback SPA; no attachment cookie/session alternative. Browser API sends Authorization. Native shells inject their own selected target's bearer. |
| Linux `packaging/linux/desktop/{app_scheme.py,app_scheme_webkit.py,client_runtime.py}` | Request body cap 64 MiB; JS byte adaptation and native `bytearray` make copies. Remote non-SSE responses cap at 128 MiB. Range is allowed, **If-Range is absent**; selected target and request-ID headers are mandatory. An element URL alone cannot satisfy these. |
| Mac `app/mac/Sources/HappyRanchApp/AppScheme.swift`, `HappyRanchSupervisor/AppAPITransport.swift` | Whole request `Data`, 64 MiB admission; remote HTTP parser caps non-SSE at 128 MiB. Local response delegate emits chunks; `AsyncThrowingStream.bufferingOldest(32)` is item-bounded and fails on a dropped event, but is not byte-bounded. Same target/request-ID issue; no media URL shortcut is already proven. |
| Connector `runtime/remote_access/{gateway.py:378,httpd.py:114,forwarding.py:185}` | Ordinary HTTP collects chunks then joins; receive uses unbounded `readline()`. Request parsing reads the whole body; response serving recomputes Content-Length (forwarded HEAD becomes 0). Existing private/shared caps are exactly 10,485,760 bytes. New remote routes are deny-by-default until explicitly admitted. |
| Native CSP in `app_scheme.py:30` / `AppScheme.swift:194` | `default-src 'none'; script-src 'self'; connect-src 'self'; img-src 'self' data: blob:; media-src 'self' blob:; ... frame-src 'none'; object-src 'none'`. No worker-src is declared. Browser daemon source search did not establish a separate attachment CSP; qualify actual served headers. |
| CLI `cli/client/client.py:221,269`, `cli/commands/threads.py:639` | Upload file object through legacy multipart; GET uses `r.content`, then `write_bytes`. Compose has multipart; explicit shared remains shared. HTTP client default timeout is 30 seconds, not proof of a transfer-wide deadline. |
| `runtime/infrastructure/db/thread_guests.py`, `thread_guest_files.py` | Guest upload reads at most 10 MiB +1; guest fetch opens a stream and copies 64 KiB chunks into guest cache subject to its existing size/cache/read-scope checks. No large guest promise. |
| Agent prompts / forwards / exports | `runtime/daemon/thread_runner.py:256` renders attachment **metadata**, not bytes (private reference presentation needs accurate IDs); `cli/thread_forward.py` quotes text with a 4 KiB bound and does not copy files. The thread route/CLI sweep found no binary thread-export endpoint. Shared reference resolution is metadata-only. These are not hidden 1 GB readers. |

TASK-20532's read-only host census found 394,768,064 private bytes across three orgs, ~885 GB
available on the runtime filesystem and tmpfs at `/tmp`; this is not quota reconciliation.
Checked source/operations docs established no scheduled private-file backup. No live
configuration, store or database changed.

## Upload operation and wire contract

The proposed base is `/api/v1/orgs/{slug}/thread-file-operations` (`B` below). Other new
endpoint paths below are relative to `/api/v1/orgs/{slug}`. Operations are random UUIDs chosen
by the client **before** its first request; they are idempotency identifiers, never credentials.
One operation is one file, bound immutably to org, permanent actor ID, proof origin, destination
and composer/draft ID. A duplicate filename creates a different operation. A retry after a
confirmed failed/cancelled operation uses a fresh ID and starts at zero. No request may change
destination, file metadata or owner on an existing ID.

All control JSON is UTF-8, ≤64 KiB, objects closed with `extra=forbid`; no coercion of
Boolean/string lengths, duplicate keys, NaN, unknown versions/fields or unbounded arrays. IDs
use server-validated UUIDs/existing ID grammars. Filename uses current 200-character validation;
MIME ≤255 ASCII bytes, normalized as today, never trusted for rendering. SHA-256 is 64
lower-case hex. Sizes/indices are nonnegative JSON integers. Request headers ≤16 KiB. Chunk
content encoding must be identity, MIME `application/octet-stream`; no multipart/base64 or
automatic decompression. Control metadata and file bytes are independently scanned; do not join
unrelated metadata fields into a synthetic match.

| Named closed type | Members (all required unless `?`) |
| --- | --- |
| `Proof` | Exactly one of `{kind:"founder"}`, `{kind:"task",agent_id,task_id,session_id}`, `{kind:"invocation",agent_id,thread_id,invocation_token}`. Raw proof stays in request/header memory, never logs, URL or receipts. |
| `Destination` | `{kind:"compose",draft_id,recipients:[permanent IDs or the founder routing literal]}` or `{kind:"thread",draft_id,thread_id}`. For this new control object, canonical recipient set 1..100, unique IDs, each ≤200 ASCII bytes; existing message APIs keep their own validation. Server resolves current names at preflight, compares permanent IDs thereafter. Human founder is never an agent participant. |
| `Begin` | `{version:1,proof,destination,display_name,content_type:null|string,size_bytes:null|integer}`. Null means unknown length; known size >1,000,000,000 refuses immediately. |
| `Control` | `{version:1,proof}`. All control actions use the identical owner/proof family. Chunk and capability calls carry this exact object as unpadded base64url UTF-8 JSON (≤4,096 decoded bytes) in `X-HappyRanch-File-Proof`, never a query parameter; authenticate before body read. |
| `EndCheck` | `Control` plus `{byte_count,sha256}` from the client; server compares its own counted bytes/digest, never trusts these assertions. |
| `Status` | `{version:1,operation_id,state,check_bytes,store_bytes,size_bytes:null|integer,chunk_bytes:2097152,next_index,expires_at,attachment_id:null|string,sha256:null|string,capacity:null|{used_bytes,reserved_bytes,limit_bytes,warning_bytes,warning:boolean},error:null|Error,committed_message:null|{thread_id,message_seq,send_id}}`. Capacity integers describe only this org; null when unavailable. No file metadata before authenticated ownership; counters are server-confirmed bytes, not message delivery. `next_index` is for current in-session ordering/status, not cross-session resume. |
| `Error` | `{code,max_bytes:null|integer,retryable:boolean}`. Refusal messages use localized catalog keys; no echoed input, filename, secret name/value/location/count, stack or filesystem path. The existing fixed org-secret refusal envelope remains exact (exception to this new Error type). |

| Endpoint | Request and successful result |
| --- | --- |
| `PUT B/{operation_id}` | Begin; 201 Status for new operation, 200 same Status for identical in-memory retry. Known size and configuration/capacity/proof checked before byte read; no attachment ID or file allocated. Divergent repeat is 409. |
| `PUT B/{id}/check/{index}` | Raw chunk plus proof header; 200 Status after counted scan/hash. Exactly 2,097,152 bytes except the last chunk; at most 477 chunks. A short chunk seals the data stream; end-check is still mandatory. Empty file sends no chunks. |
| `POST B/{id}/checked` | EndCheck; 200 Status in `storing` only after full EOF, length/hash agreement and clean metadata/file. Persist checked manifest, length, digest, original snapshot revision/availability and owned staging intent now. |
| `PUT B/{id}/store/{index}` | Raw chunk plus proof header; 200 Status **only after** full-chunk hash agreement and write completion. Sequential, identical manifest including last-chunk size; no sparse offsets. |
| `POST B/{id}/finalize` | Control; 200 ready Status only after length/whole hash verification, fsync, atomic staging rename and metadata COMMIT; identical repetition returns the same attachment ID. |
| `POST B/{id}/status` | Control; 200 Status. POST keeps invocation/session proof out of URLs. Read only: never finalizes, retries, sends or deletes. |
| `POST B/{id}/cancel` | Control; 200 terminal cancelled Status only after positive cleanup/release proof; 202 cancelling Status while an owned writer drains; ready staging may be cancelled before bind. Already bound returns 200 bound Status, never “cancelled”. |
| `GET /thread-file-capabilities` | Bearer + Control header, validate founder/task/invocation as above without consuming proof; 200 `{version:1,max_file_bytes,max_files:5,chunk_bytes:2097152,large_uploads_enabled:boolean,capacity_configured:boolean,streaming_reads:boolean}`. No storage paths. Missing endpoint means old daemon. |

States are `checking → storing → finalizing → ready → bound`, with terminal `failed`,
`cancelled`, `expired`; `cancelling` serializes cancellation, and `held` retains uncertain
filesystem custody/accounting. All mutations serialize on the exact operation; cancellation is a
state transition, not a second writer. One request body per operation, two active chunk bodies
per daemon, one per org; extra work gets 429 `upload_busy` plus `Retry-After`, without reading a
body. There are at most 20 live operations/org and 100/daemon, including ready rows; per-actor
at most five. Before clean admission only two operations can retain scan state; others are
client-queued, not server-buffered.

Status/error HTTP mapping is closed: 400 `invalid_request`/`invalid_order`; 401
`authentication_required`/`proof_invalid`; 403 `not_participant`/ `operation_owner_mismatch`;
404 `operation_not_found`; 409 `operation_conflict`, `chunk_conflict`, `source_changed`,
`proof_consumed`, `thread_not_open`, `operation_not_ready`; 410 `operation_expired`; 413
`attachment_too_large` (`max_bytes=1000000000`), `attachment_quota_exceeded`; 422
`too_many_attachments`/ `invalid_metadata`; 429 `upload_busy`; 503 `store_unavailable`,
`large_uploads_disabled`, `capacity_unconfigured`, `usage_unavailable`,
`disk_capacity_unavailable`, `operation_held`; 507 `disk_full`. Other Error members are
null/false unless specified: retryable true only for busy, unavailable and disk errors after
status confirms no uncertain effect. Existing native no-target/busy/target-change envelopes keep
their existing meaning. Secret refusal is fixed 409 `org_secret_content_refused`, no-store, not
an upload success or automatic retry.

### Ordering, proofs, lengths and deadlines

Every call needs the existing daemon bearer. Founder retains founder authority. Task agents
revalidate enrolled identity, active task ownership, exact active session and recovery-session
exclusions at **each** mutation. Reply agents revalidate the exact pending invocation, allowed
purpose and thread participation at each mutation, including after body read before accepting a
state change. Existing-thread task sends also recheck participation and existing send gates.
Compose operations bind validated intended recipients, never create an empty public thread to
obtain an ID. Operation IDs do not substitute for these checks.

An upload never consumes, extends or refreshes proof authority. On session end, invocation
expiry/consumption or timeout, mutations refuse, nothing new is published, and lifecycle cleanup
settles never-bound staging under the predicate below. Recheck after body read and at the
message effect boundary, not just at Begin. No upload lease extends the session/invocation.

**Receipt-only exception**, identical for an ended task session and a consumed invocation: with
current bearer, validate the original immutable actor + task + session binding, or original
actor + thread + invocation binding, against its historical row. It may POST status for **only
its own exact operation/send ID**, returning only the stored Status/send receipt (capacity
null, no fresh source lookup or org census). Nothing else: no
content, list, new upload, cancel, finalize, bind or send authority. Preserve current
participation checks and non-leaking ownership errors; receipt status cannot revive a proof.
Store verifiable original session/invocation identity without raw credentials. A fresh
session/invocation starts new uploads at zero. A lost send response can therefore reconcile the
original committed/failed/held receipt after retirement.

For a duplicate chunk, compare length and hash of the **entire** duplicate with the recorded
current-pass hash; exact replay returns current Status with no append or counter change.
Different bytes invalidate the operation as `chunk_conflict` (or `source_changed` in pass 2);
old checked bytes are never silently replaced. A gap, parallel request or wrong phase refuses.
During pass 2, recheck duplicate bytes against the pass-1 manifest, including the last chunk.
After restart no chunk retransmission/resume is accepted.

The server counts actual bytes, including the first byte beyond the allowed total. Truthful
oversized Begin or body Content-Length refuses before read. Without length or with lies: stop at
chunk cap +1 or total cap +1; refuse and discard. HTTP truncated/contradictory framing is
invalid, never EOF success. Client-declared small file cannot hide trailing bytes: checked
requires actual EOF, exact declared size when present and whole digest, and no accepted later
chunk. Unknown size reserves the full 1 GB, with at most 477 chunks; a full final chunk is
sealed by EndCheck. A 1,000,000,001-byte file cannot pass by omitting its last byte and
asserting the original digest. A malicious caller deliberately uploading a different ≤1 GB
prefix is simply uploading a smaller file; the server cannot know untransmitted source bytes.

Use a 120-second **byte inactivity** timeout and 24-hour custody deadline from Begin; status
polls do not renew either. Scan progress is internal work, not network activity. Ready staging
displays the same custody expiry. A proof's earlier lifetime always wins for upload/send
authority; custody is not authority.

Agents run the CLI on the daemon host over loopback. The default session budget is **1,800
seconds** (`runtime/config.py:78`); thread execution uses it unless the existing invocation
timeout override is configured (`thread_runner.py:1598`). Conservative sizing estimate for five
1 GB files: 10 GB client reads + 10 GB server check/store + 5 GB fresh-send scans = 25 GB of
byte work. At an estimated aggregate 50 MB/s this is 500 s; 4,770 chunk round trips at 2 ms add
~10 s, leaving ~90 s allowance in a 600 s transfer/send estimate. This fits a **fresh** 1,800 s
session, not an arbitrary remaining task window. P4/P6 must measure real matcher/disk throughput
and remaining live time; CPU/contention can exceed this estimate. Finish upload **and send**
within the live session/invocation or fail without publication and clean staging. Never raise
timeouts or refresh proof to make the estimate pass.

Slow-link sizing concerns founder clients: two passes of 1 GB take at least 1,600 s at 10 Mbit/s
or ~4h27m at 1 Mbit/s; five files at 10 Mbit/s take ~2h13m. 954 chunk calls/file add ~95 s at
100 ms RTT, excluding scans/control calls. Founder transfers exceeding the custody deadline fail
honestly; no cross-session resume or slow remote-agent execution promise follows.

### Secret admission and changing source files

Begin selects one immutable `Snapshot` through existing `snapshot_for` after auth and validates
authored metadata under it. The whole logical upload uses this **same** snapshot for check,
store and finalize; store/finalize verify checked byte identity rather than silently switching
snapshots. Every file is one matching stream across all network chunks: retain at most
`max(value_len)-1` bytes (≤65,535), feed `Snapshot.contains` an iterator that includes carry
plus new data, and advance carry exactly once for a new chunk. Separate calls to
`contains((chunk,))` without carry are incorrect. Matching remains exact UTF-8 substring at all
nonempty lengths, any MIME, no transformations. Work runs off the event loop with a bounded
worker queue and cancellation points.

Until complete clean EOF there are **no file bytes, authored metadata, digest manifest,
attachment allocation or shared lookup on disk**. Only content-free operation
ownership/reservation/timeout bookkeeping may persist, like existing lock bookkeeping. Chunk
hashes and source metadata remain RAM-only then. After clean EOF persist the checked
receipt/manifest; only then create a private file. Each pass-2 chunk is buffered fully, verified
against its pass-1 SHA-256 and only then written. Verify whole-file hash/length again before
Ready. A changed local file, MIME/name or byte causes `source_changed`, no Ready publication;
CLI uses one open regular-file descriptor for both passes, seeks to zero and compares fstat
identity/size/mtime plus hashes. Browser reuses the captured File object and slices; identity is
still proved by server hashes, not File timestamps.

| Secret-store event | Upload already begun | New send / compose binding |
| --- | --- | --- |
| Add, Replace or Delete during either pass/finalize | Finish only original snapshot's exact checked bytes, as existing one-command semantics permit. No new content fields may enter that admission. | Select one **fresh** current snapshot for all text/metadata and every referenced file; stream-scan all bytes before any message/bind effect. Newly matching values refuse the whole send; Ready files/draft remain for correction. |
| Store temporarily unavailable after a usable snapshot was selected | Pinned usable snapshot stays authoritative; no store reread needed to store/finalize the identical bytes. | Fresh snapshot failure returns closed 503; no send/bind. |
| Genuinely `key_locked` with no usable key at Begin/send | Preserve the current documented allow-without-matching gap; record availability in the private admission receipt. Never manufacture `key_locked` from a different error. | Same existing policy at that fresh admission. Do not claim split-secret protection in this state. |
| Retained usable key despite keyring lock | Continue matching normally. | Fresh snapshot uses retained usable key normally. |
| Restart loses pre-clean snapshot/carry/hashes | Mark checking operation failed (`operation_expired` receipt reason); nothing to spool/recover. | A later fresh upload/send needs a fresh snapshot. Prepared clean receipts can recover identity, not authorize new content or token use. |

Keeping a snapshot across chunk requests is one logical command, not a new current-only
exemption for messages. No accepted historical sent bytes are rescanned just to download them; a
new authored reference/copy is checked at its own admission. A later match does not authorize
deleting the existing file.

## Private staging, atomic bind and message status

Stage checked bytes at `<org>/threads/.upload-staging/<operation_uuid>/`, 0700 directories/0600
files, generated names only. Validate no-follow descriptors, regular/single-link files,
containment and same-device rename. Reject tmpfs or other memory-backed staging before writing;
never use default tempfile/TMPDIR. Until send, a New thread has only private draft custody: no
thread/message, inbox event, Shared Artifact or discoverable attachment.

Proposed additive org-owned tables (new installer validates existing layouts; no existing column
is renamed/reinterpreted, no overloaded audit task_id):

| Table | Required persisted facts / constraints |
| --- | --- |
| `thread_file_operations_v1` | org-local UUID PK, actor/proof-origin IDs and verifiable historical task/session or invocation identity (never raw credentials), destination IDs, phase/CAS revision, lease/deadline, reserved size; after clean only: name/MIME, size, per-chunk hashes, whole hash, admission revision/availability, attachment ID, staging file identity, cleanup state, eventual send/thread/seq. Before clean contains control facts only. |
| `thread_file_usage_v1` | Reconciled physical usage epoch, per-operation reservation, materialized bytes, holds; uniqueness by operation; no second independent quota owner. |
| `thread_message_operations_v1` | unique `(actor_id,send_uuid)`, canonical request digest, destination/proof origin, state, original thread/seq/result and content-free failure; exact attachment-op list after successful content admission. A pre-admission in-progress row stores only routing/control IDs (including selected operation IDs and legacy reference identifiers), not rejected authored text/digest. |
| `thread_file_bind_intents_v1` | send UUID, operation ID, generated source/destination, no-follow inode/device identity, size/hash, phase; durable before filesystem moves, settled by message transaction/recovery. |

Keep standard `thread_scoped_attachments` / `thread_message_attachments` projections and old row
meanings; add checksum/operation side tables, without invented legacy digests. Installation is
explicit additive org initialization, not GET-time migration. Read-only old DB access stays
read-only. Reader-floor releases understand large standard rows; pre-feature binaries/old
CLI/Blob readers are not qualified rollback targets.

Extend existing JSON compose, compose-as-agent, reply and send bodies with an optional closed
`file_commit={version:1,send_id,operation_ids:[UUID...]}`. Keep existing body/ref shapes
otherwise; file operation refs plus legacy/shared refs total ≤5, no duplicate op. Require
file_commit only when at least one new file operation is referenced. Zero-file and legacy-only
sends keep existing behavior; do not claim retroactive idempotency for old clients. New endpoint
`POST /thread-message-operations/{send_id}/status` takes Control and returns exactly
`{version:1,send_id,state,thread_id:null|string,message_seq:null|integer, error:null|Error}`,
with states `not_started`, `checking`, `committing`, `committed`, `failed`, `held`. UUID
uniqueness is scoped to immutable actor/org. Ownership mismatch is 404; no request
body/recipient/name leakage.

Algorithm for send:

1. Authenticate current caller and exact destination; serialize the send ID and
   referenced file operations. Canonicalize/freeze submitted text, subject,
   explicit and body-derived recipients, legacy refs and file-op IDs. Same
   send ID + different payload/destination is 409 `operation_conflict`. Hold
   unsent files against cleanup while the command scans.
   **Pre-admission replay clarification (EM TASK-20668):** before successful
   content admission, persist only immutable actor/send/destination/proof-origin
   and selected operation/legacy-reference control IDs. Different controls conflict.
   The live daemon holds the frozen authored payload only in RAM: identical live
   repeats join/replay; different authored input conflicts. Once a pre-admission
   failure is confirmed (including a scan crash settled by recovery), matching
   controls return its original content-free failure and HTTP status regardless
   of authored text. Never rescan or compare rejected text after that terminal
   failure; retry needs a new send ID. After admission, persist the canonical
   request digest and compare the complete payload on every replay. Validate all files Ready,
   same draft/destination/owner; a pending upload cannot become an implicit send.
2. Under one new current secret snapshot, stream-scan all selected bytes,
   including shared legacy refs, plus authored text/metadata. Select shared sources
   **without lookup side effects**: resolve each submitted name/pin to exact
   generation, SHA-256 and descriptor identity (device/inode/size/mtime/ctime),
   freeze metadata and scan that descriptor. Carry this resolved record, not a
   floating name, to the transaction. Private sources also use immutable
   descriptors and verified identity/hash. No DB writer lock across network
   upload or long scan. New secret refusal/failure leaves all Ready files intact;
   immutable submitted files cannot be replaced during the scan.
3. Revalidate participation, thread open status, recipients/current naming and
   invocation/task proof at effect boundary. Under the same writer interval,
   CAS each shared selected generation/hash/identity and its current lifecycle
   eligibility against the frozen record. An unpinned name replaced meanwhile
   must refuse `source_changed` or restart the whole fresh-snapshot scan; never
   normalize it to an unscanned generation. No side-effectful lookup before
   admission. Allocate the **real** thread ID for
   compose only now. Persist content-admitted bind intents; rename checked files
   to `<org>/threads/<real_id>/attachments/<attachment_id>`, fsync files and both
   directories. Names/IDs are unique; never overwrite another file. A move is
   still unavailable to ordinary list/GET until COMMIT.
4. One caller-owned SQLite transaction writes thread/message, standard private
   attachment rows, message refs, operation `bound`, send receipt `committed`,
   invocation consumption/settlement and existing durable arrival/delivery work.
   No per-file transaction can publish half a message. Existing shared generation
   binding uses that exact frozen generation. **Repeat the generation/hash/identity
   and lifecycle CAS inside this publication transaction, immediately before binding/COMMIT**;
   a change since the durable intent aborts publication and compensates/holds the
   owned renames under the existing predicate. No later floating lookup. On COMMIT, transfer reservation
   to sent usage exactly once; outbox/events can replay from their original IDs,
   never create a second message. Reuse existing delivery recovery; do not invent
   a separate best-effort post-commit token queue.
5. Return the ordinary endpoint result plus `{send_id,message_seq}`. Receipt
   lookup returns that exact result identity if the response was lost. It checks
   the original immutable proof binding and participation under the receipt-only
   exception above, including ended task sessions; it never authorizes a new send. GET/status never send. Preserve idempotency
   tombstones while the message exists; no TTL may enable duplicate send IDs.

Confirmed pre-effect failure is terminal for that send ID. Explicit Retry uses a new send ID and
the same Ready file operations, only after the old receipt is terminal. Unknown/held/in-progress
blocks Send and Enter. Linearized `not_started` under the same ID lock permits explicitly
issuing that original ID; a delayed original request cannot create a second message ID. Finalize
status recovers the original attachment, send status the original thread/seq. Retain send-ID
tombstones while the message exists. Compact terminal upload manifests only after
digest/ownership projection or proven cleanup; retain ID/owner/outcome tombstones and never
recycle an ID.

## Cancellation, crashes and bounded cleanup

Cleanup covers only positively owned, **never-bound** protocol staging, not
historical/sent/private/guest/shared files or unknown directories. State, bind, cancel and
expiry use the same operation lock and SQLite CAS; send pins Ready inputs. A dropped connection
is uncertainty, not cancellation.

Before unlink, prove terminal/expired state, no writer/send pin, generated path plus exact
no-follow device/inode/single-link identity and known extent/hash, and absence of **all**
standard references and committed bind/send receipts in the same DB writer interval. Include
both rename-intent paths. Missing queries, identity/replacement/hardlink/symlink or uncertain
COMMIT means held/count bytes, with content-free diagnostic; a dead-looking PID or lost reply
proves nothing.

Restart recovery requires the existing exclusive daemon lifetime/org-access fences. Reconcile
only these journals in persisted batches ≤100 operations or 10 s/tick. Live expiry checks
once/minute under the same locks. Uncertain custody remains held and can close new admission;
recovery never deletes a sent file.

| Interruption point | Durable state, recovery owner and client result |
| --- | --- |
| Before Begin admission / response lost | No file. UUID status distinguishes no row from checking reservation. Identical in-session Begin may replay; different input conflicts. |
| During pass 1 / secret refusal | No file/digest manifest/authored metadata on disk. Drop keeps RAM only to inactivity/deadline; cancel clears RAM and releases content-free reservation. Restart marks nonrecoverable checking state failed and releases reservation under exclusive recovery. |
| Clean EOF before manifest COMMIT | Same as pass 1 if no committed clean receipt; cannot start pass 2. |
| Manifest committed, before file creation | Receipt identifies this operation, no published file. Restart invalidates upload continuation and cancels staging; exact absence releases reservation. |
| Create file before inode-receipt COMMIT | Durable create intent names only this generated exclusive slot. Do **not** infer inode ownership from that name alone: retain any unrecorded file as held/count it. Recovery requires explicit identity evidence; no uncontrolled orphan is lost from accounting. Reserve before create. |
| During pass 2, disk-full, network drop or cancel | Only checked chunks can be present. Serialize/stop owned writer, close descriptor, remove exact known inode under cleanup predicate. Truncated chunk never appended. Disk-full can also prevent receipt updates: durable prior intent/reservation stays held until recoverable; never announce cancellation without proof. |
| Final fsync / rename / Ready metadata failure | Prepared receipt survives. Recovery stream-verifies recorded inode/length/hash and completes Ready only if commit outcome proves it safe; otherwise terminal cleanup/held. Status may say finalizing/held, never fabricate Ready. No re-upload to the same ID after restart. |
| Ready, before send; expiry / explicit Remove | Remove is cancel of Ready staging. Only never-bound files qualify; ready files survive ordinary failed sends until explicit removal or their displayed deadline. |
| Send scan / before bind intent | No message or persisted authored digest. Restart makes the attempt confirmed failed only after excluding a committed receipt; files still Ready, no pending send pin. Matching control IDs replay that original content-free failure/status regardless of authored text; different controls conflict. No rescan; retry needs a new send ID. |
| Bind intent COMMIT / any subset of renames / before message COMMIT | Intent accounts for every source and destination. Exclusive recovery checks the message/receipt transaction first. If uncommitted, return matching files to Ready with same-filesystem reverse renames, or hold exact uncertainty; no automatic send. Staging expiry can then clean only under the predicate. |
| Message COMMIT / response lost | All file refs, bound ownership, message identity and receipt committed together. Recover/send status yields same thread/seq; **never compensate/delete**. Original durable delivery work continues, no duplicate invocation/message. |
| After committed cancel / response lost | Tombstone returns cancelled; no new allocation or unlink on replay. Retry starts fresh only after this proof. |
| Daemon restart with unknown old process/lock custody | No cleanup or new publication until normal exclusive recovery proof. An expired deadline or dead-looking PID alone grants none. |

After confirmed Cancel/Retry/drop cleanup, no unreferenced **unaccounted** file remains;
replacement/missing-proof tests must instead retain visible held bytes. Refreshed clients may
inspect original receipts; transfer restarts at zero under new authority. Ready files bind only
in their original still-live draft.

## Capacity and accounting

One org-owned service counts all private bytes: old founder/agent/guest files, Ready staging,
partial materialization, intents and held objects plus outstanding reservation, once by proven
identity. Shared/task stores keep separate accounting; guest limits remain extra gates.
Reconcile refs with a no-follow filesystem inventory (≤100,000 entries/60 s per epoch, persisted
cursor). Incomplete/unsafe/changed inventory closes new admission as `usage_unavailable`, not
zero usage; authorized historical reads remain available. No migration/deletion to fit quota.

Use **one reserve/materialize/release seam for every retained private writer**: new operations
at Begin, legacy single/multipart uploads including private compose, and guest uploads. P4
implements the seam and new-operation caller; P5 integrates **all legacy callers** (`threads.py`
standalone and multipart compose/reply writes, `db/threads.py` private compose) and
`db/thread_guests.py.upload_thread_guest_attachment`. P10 cannot activate policy until those
callers and mixed-writer races pass. Shared/task writers stay separate.

At new-operation Begin, after auth/metadata/size checks (or after existing bounded
whole-content admission for small/guest uploads), a short atomic transaction reserves known length (1 GB
for unknown new-operation length), under org accounting plus a daemon-wide filesystem
reservation lock. Commit that content-free receipt **before any retained file write**. No DB
writer is held across network transfer or a long scan. Small/guest ingress remains bounded RAM;
their existing file, seat and cache limits remain additional gates. Pass the reservation to the
caller-owned publication transaction; materialize exactly once or release only after proven
absence. A crash between reservation, file creation and row COMMIT leaves an accounted
intent/reservation; unknown extents/inodes remain held. Do not infer zero usage from a missing
attachment row.

Reserve one full disk copy plus bounded journal/block/inode overhead; renames do not duplicate.
As bytes materialize, move their allocation out of outstanding unmaterialized reservation.
Before writes require `available_bytes - outstanding_unmaterialized_reservations -
new_reservation >= configured_free_disk_floor`; equality admits. Check statvfs/inodes before
each chunk and finalize. Cross-org writers share the filesystem fence. Other host writers can
still cause ENOSPC: return 507, never Ready, and retain uncertain journals/bytes in accounting.

A1 epochs bind to the observed `threads/` device/inode and revalidate that
identity at reserve (including replay), usage, check_write, scan resume and
completion. Directory mtime/link count are not bindings; normal additions do
not replace the root. Other manual changes within the same tree between scans
are outside this repair. Inventory and unreleased allocations use the maximum
observed/materialized/held extent per device/inode, adding outstanding reserved
bytes separately. One physical file occupies an inode at a time; reuse may
conservatively retain old bytes but never discounts a new observation or intent.
Before the create receipt, observed bytes and the full unknown-inode reservation
are counted separately. Receipt signatures are not required: same-filesystem
Ready/bind/compensating renames, chmod and fsync need no capacity call, and scans
between cumulative receipts remain usable. Scan-time path/stat and generation
checks still invalidate a changed traversal; restart then counts once.
Release zeros only its own reservation; an
observation sharing its inode invalidates the epoch for a fresh scan instead of
being deleted. A2 drains the writer and references, unlinks every owned name,
releases the old allocation, then publishes a replacement allocation; an
unreleased inode collision refuses materialization even after unlink.

Unconfigured legacy `reserve(..., protocol=False)` applies only to files up to
10,485,760 bytes (10 MiB); larger requests refuse with `capacity_unconfigured`.
Within that bound it still never refuses or waits for a scan, DB or filesystem
fence. Its `CapacityResult.custody` is an explicit
`LegacyWriterCustody` with `recorded: bool` and `close() -> None`. P5 must retain
it across the existing write and publication, drain any cancelled worker, then
close in finally. A nonblocking shared kernel lock on the persistent per-org
`.thread-file-writers.lock` plus one appended/fsynced content-free byte per
admission prevents a complete epoch while the writer lives, and detects writers
that finish during traversal. Inventory takes nonblocking exclusive custody at
start/checkpoints through COMMIT and checks the lock device/inode/admission
sequence at every cached use. Process death drops custody; a restarted scan
counts the file. Never unlink/truncate/replace the lock or transfer/duplicate
its descriptor. No legacy writer is wired by A1.

If custody/invalidation cannot be durably recorded, reserve still returns
unenforced with `custody.recorded=False`; this alone cannot prevent later trust
when all recording paths are unavailable. **P5/P10 must hold an external
org-wide admission/activation barrier before starting unenforced writers; keep
configured admission and cached-epoch trust disabled after any unrecorded
result.** Drain all writers/publication workers or prove them dead, restore safe
storage/locks, and complete an explicit `inventory(restart=True)` under that
barrier before configured admission. Apply this also after uninstrumented or
uncertain periods and restart where uncertainty cannot be durably remembered;
no timeout or old complete epoch proves a drain. Exact signatures and transaction
order are in [the capacity contract](../agent-guides/contracts/thread-file-uploads.md#capacity-owner-exact-a2--p5-interface).

Configuration is explicit org policy in `org/config.yaml`:
`private_thread_storage={limit_bytes,warning_bytes,over_limit_policy}` and filesystem
`private_thread_free_disk_floor_bytes`. `limit_bytes`/floor must be positive integers,
`0<=warning_bytes<=limit_bytes`; policy is exactly `refuse_all_new_files` or
`refuse_files_over_10_mib`. Missing/invalid values leave large admission off
(`capacity_unconfigured`). Fresh orgs are seeded with the approved policy and a
**10,000,000,000-byte floor**, not a provisioned guarantee; reserve the floor once per filesystem,
not once per org. Configured legacy/guest writers enforce capacity even with large uploads off;
only unconfigured paths retain the ≤10 MiB fallback. The [runtime guide](../agent-guides/runtime-and-configuration.md#private-thread-storage-operations)
owns installation, drain and fresh-inventory precautions for existing orgs.

For a hard total, require `used+reserved+incoming<=limit`. For the recommended small-file
exception, apply that inequality to files >10 MiB; smaller ones may cross it but still require
floor/inode headroom. At/above the configured warning, show an org storage warning on
selection/status and content-free operator health; do not call a warning a refusal. A confirmed
quota refusal reports 413 with used/reserved/requested/limit through a separate closed capacity
detail `{code,max_bytes,retryable,used_bytes,reserved_bytes,requested_bytes,limit_bytes}`; no
filenames or other org's usage. At exact total allow; +1 refuses for the selected policy.
Reserve all five before transfer only if all fit; otherwise keep accepted Ready rows and show
per-file refusal, never implicitly send fewer files. Cancel/expiry releases only after proof
bytes are absent; lowering a limit does not evict existing files or revoke already-reserved
uploads.

## Streaming reads and every existing reader

Upgrade private GET and add HEAD at the existing authenticated attachment URL; do not create a
second public download endpoint. Current founder/agent access, participation, invocation
purpose/status and source existence checks run before headers on **every** new GET/HEAD/range.
Include matching checks on bounded segments of a long response (per 2 MiB or 5 seconds,
whichever first) so revoked access closes the stream; already delivered bytes cannot be
recalled. A new range cannot inherit authorization from the old range. Ordinary sent reads do
not rescan secrets or acquire upload admission. New agent readers use the same bounded proof
header; retain the existing query proof form for old CLI compatibility, without adding proof to
any new URL. Founder readers retain their existing actor selection and bearer path.

Open a no-follow, regular immutable file descriptor after resolving its exact authorized
thread/attachment or shared generation. New files use stored SHA-256 as a strong `ETag`
(`"sha256-<hex>"`); legacy small files can be hashed in bounded blocks on the held descriptor,
without rewriting historical metadata. Identity includes device/inode/size/mtime_ns/ctime_ns,
and digest at publication; detect unexpected replacement before returning a new range. Do not
call mtime alone a strong ETag. No compression/content transformation; bytes and lengths are
original.

| Request | Response contract |
| --- | --- |
| GET, no Range | 200, exact Content-Length, Content-Type, safe existing Content-Disposition, ETag, `Accept-Ranges: bytes`, `Cache-Control: private, no-store`, `X-Content-Type-Options: nosniff`. Yield ≤64 KiB blocks with awaited backpressure; close descriptor on disconnect. |
| One valid `bytes=start-end`, `start-`, or `-suffix` | 206, inclusive clamped end, exact `Content-Range: bytes start-end/size` and selected Content-Length. Seek descriptor directly, never read preceding content. Empty file has no satisfiable byte range. |
| Invalid, multiple, unsatisfiable or oversized Range syntax | 416, `Content-Range: bytes */size`, no file body. Bound header parsing to 256 bytes/64-bit checked integers. Suffix zero, negative values and start>=size refuse. Multiple ranges are unsupported, not concatenated. |
| If-Range matching strong ETag | Honor range. Weak validators or mismatched validators mean 200 full representation by HTTP semantics; bounded preview client must detect 200 and abort before consuming beyond its budget, not call `.blob()`. No Last-Modified/date If-Range promise in v1. |
| HEAD | Same auth/identity/representation headers as no-Range GET, no body; ignore Range per GET-only Range semantics. No reads that allocate a whole file. |
| Missing/replaced/held file or access loss | Existing non-leaking authentication/denial/lifecycle result or content-free 404/503; no “expired” inference, no alternate generation/source. After headers, terminate body on failure rather than appending JSON to file bytes. |

Use the same range/identity primitive behind **existing** shared authorized delivery where the
viewer needs it; preserve generation pins and lifecycle checks. Legacy shared ≤10 MiB Download
remains usable throughout rollout. A bounded prefix fetch must cap actual consumed bytes at
limit +1 even if metadata lies or a server/proxy ignores Range. Never trust Content-Length
alone.

| Reader (current behavior above) | Required bounded behavior / preserved scope |
| --- | --- |
| Private route `get_thread_attachment`, store `read` | Route uses streaming descriptor API; keep a separately capped `read_small` for genuine small callers, never an unbounded helper with a raised constant. GET/HEAD/ranges independent of large-upload switch. |
| `_admit_message`, founder/agent compose/reply/send, re-referenced/forwarded attachments | Fresh-snapshot streaming scan of each descriptor, all ≤5 files serially before message effects; max file size does not bound a memory allocation. Shared lookup/admission follows existing no-effect-before-check order. New private references cannot be retargeted across threads. |
| Web viewer + artifacts Download + native byte adapters | Bounded text/image/PDF paths keep Phase 1 budgets; large media/Download use transports below. No full 1 GB Blob, ArrayBuffer or FormData body. Ordinary file selection stops calling uploadArtifact. |
| CLI `get_thread_attachment`, `threads attachments get`, `--attach` | HTTP `stream`/`iter_bytes` into owned destination, bounded chunks/progress; two-pass file reader for new uploads. Legacy shared downloads remain under existing 10 MiB bounds. |
| Guests `read_outgoing`, `fetch_thread_guest_attachment`, `ThreadGuestFiles.receive` | Separate frozen 10 MiB file constants, 10 unattached/50 MiB outgoing and 100 MiB incoming cache. Preflight size and enforce actual count while streaming; a large participant file is refused by guest fetch, no scope/limit widening. |
| `thread_runner._render_attachments_for_prompt`, CLI read/list, DB `_attachments_for_messages`, shared reference projections | Metadata only; present a valid private attachment ID/fetch instruction, not `artifact:` with an empty name or inline binary. Prompt/token budgets remain. |
| `cli.thread_forward.build_forward_body_from_thread` and daemon forwarding | Existing text quoting remains bounded and does not secretly copy binary. Any explicit fresh attachment copy goes through ordinary admission/current source access and a fresh upload operation, no cross-thread private alias. |
| Task attachments (`attach-upload`, task recall/ancestor resolution) | Separate task cap/type/ownership remains. `happyranch attach-upload` is **not** renamed to the large-thread uploader. No task handoff escape through Shared Artifacts. |
| Exports / backup / remote pipe consumers | No binary thread export found in current route/CLI sweep; future export must stream each entry and never zip/read all files in RAM. Metadata exports stay metadata. Operator backups stream accepted files with consistent DB/journal manifests; no claim a backup is installed. Native direct and remote pipe consumers must meet next section's bounds. |

## Browser authentication, playback and Download

The required browser origin is existing loopback HTTP (`127.0.0.1`/`localhost`), a trustworthy
origin with service workers. Default loopback binding and localhost-only bootstrap already
exclude HTTP LAN access; remote clients use the native connector. No bootstrap/access change is
needed.

Serve `/attachment-stream-worker.js` first-party with **root SPA scope**, so the thread page is
controlled; intercept only `/attachment-stream/`. Allow `worker-src 'self'` where needed, never
an external worker. A live controlled page registers over MessageChannel exact
org/thread/attachment/shared generation, ETag, mode and connection generation. Retain
registration in worker RAM only; no body, bearer or registration in CacheStorage/IndexedDB.
Worker restart requires fresh registration. Request the existing bearer from the live owning
page for each daemon request, which still executes every existing access check.

**Download:** generate an unguessable 128-bit-or-stronger registration key, expire unused
registration after **30 seconds**, consume atomically on the first matching request, and refuse
`Sec-Fetch-Site: cross-site` when present. Bind exact source/ETag; a request cannot substitute
any route or source. Do **not** require browser-proven initiating `clientId` on Download:
navigation/download engines may omit it. The live registering owner must still supply bearer
authority. The virtual address is only local dispatch; the daemon never accepts it as authority.
This grants no new daemon access: same-origin loopback script can already obtain the bootstrap
bearer. An unguessable local key is not a public URL, credential or substitute for the daemon's
bearer/participation checks.

Use a normal navigation to the registered address with streamed Content-Disposition attachment
(Chrome's `download` attribute failed in the scratch probe; Firefox also supports that
attribute). Stream pull-driven, sequential **≤2 MiB authenticated Range slices**, verifying 206,
exact Content-Range/length and strong ETag before enqueue; reject a 200 fallback. Keep at most
one slice in flight and no preceding-slice retention. Each upstream response is bounded; the first direct-stream trial did not establish a memory
plateau. A user-selected File System
Access writable is optional where available; no full Blob fallback. Record worker and
browser-process memory, not heap alone. Viewer close preserves handed-off Download;
owner/page/target retirement aborts its authority. Say Download started after actual handoff,
Saved only with an observed completion; otherwise expose interrupted/unknown status honestly.

**Media:** registrations persist until their owner retires them, permit repeated
Range/If-Range/HEAD, and **must match `FetchEvent.clientId`** to the owning page. Forward each
authenticated bounded range, validate identity, pipe with backpressure, and abort on
retirement/access loss. Initial metadata ≤8 MiB; seek to 90% reads near that offset, never the
preceding 90%. No autoplay; explicit playing intent is separate from buffering/seeking. Pause
invalidates older completions; repeated paused seeks stay paused. Unknown duration disables
Seek.

No worker/control support means honest unavailable transport with draft/Ready custody retained.
No insecure-origin flags, cookies, URL bearer or access relaxation. Codec/browser qualification
and full 1 GB acceptance remain P7/P9 work; the installed-browser scratch receipts below cover
only their named cases.

## Linux GTK and macOS native shells

Two-MiB raw uploads fit the existing 64 MiB body cap locally/remotely. Preserve general
body/response caps and selected-target/request-ID admission; allow only the exact
file-proof/idempotency and If-Range headers required here. Validated attachment transfers may
exceed 128 MiB total with advertised exact size and bounded responses; ordinary responses and the SSE exception retain
their existing behavior.

One **Main document** registers exact source/ETag over the existing bridge. Native binds it to
the owning webview plus **document and target generations**; retire registrations, active reads
and callbacks on navigation/target switch. `frame-src 'none'` and the single first-party Main
origin establish this owner; do not invent a Main-frame field on later media requests that
platforms lack. The scheme handler checks its webview/current generations/opaque registration,
generates request ID/target headers itself and injects the existing native bearer into the
unchanged daemon GET/HEAD. A bare API media URL cannot bypass target/request-ID checks. Never
expose bearer or remote origin in a resource URL.

Preferred media mechanism: **short 206 slices, maximum 2 MiB/request**, including for an
open-ended engine Range. Report actual slice Content-Range/length and full representation
size/ETag. The engine must request continuation and direct seek ranges. At most one slice in
flight per media registration, four native read slots total; avoid concurrent opaque
accumulation. A stalled request can hand at most one slice to WebKit. This is a per-request
bound, not proof that the engine evicts earlier slices: product memory/paused tests must show
that. No consumer-credit callback is assumed from WKURLSchemeTask.didReceive or GTK scheme
completion. Mac's existing AsyncThrowingStream is item-bounded at 32, not byte-bounded; retain
dropped-event failure and additionally bound chunk/event bytes and transport queues within the
8 MiB application budget.

**Qualification and fallback:** P2's first step repeats the private Broadway probe below on the
target build and checks codec/control responses, continuation, 90% seek and stalled memory. The
current WAV attempt failed at format sniffing, so it does **not** establish whether WebKit
continues short 206. Do not ship an assumed working scheme-media path. The same fixture works in
the native GStreamer scratch probe below. If short 206 fails after codec/control qualification,
P2 uses the existing platform GStreamer stack's random-access `appsrc` (`need-data`/`seek-data`,
bounded byte queue and decoder/sink limits) behind the same bridge controls; no webview
whole-file stream. Extend the proven native WAV core to real rendering/controls and qualify it
in the same disposable venue, with synthetic bearer Range reads; an unavailable required
platform API returns a concrete blocker, no new dependency or scope waiver.

P3's first step runs the equivalent short-206/seek/memory probe on Mac in its authorized native
venue. **NOT VERIFIED here; no Jenkins run was started.** If WKWebView does not continue, use
native AVPlayer with `AVAssetResourceLoaderDelegate` bounded requested-offset/length
fulfillment, cancel obsolete loads and cap aggregate pending bytes; qualify memory and supported
codecs before selecting it. That changes media ownership/rendering to native plus bridge
controls, not daemon auth, upload or Download. Neither complete native player is qualified by the scratch core probe; implementation cannot enable large uploads until the selected native path satisfies
T19/T22/T25.

**Full Download bypasses the webview.** User action opens the native Save dialog; stream
authenticated local/remote bytes to a new owned `.part` sibling, count/hash, fsync and rename
after completion. **Every remote native full Save/Download uses sequential authenticated Range
requests of at most 2 MiB**, writing each validated slice before requesting the next. Require
exact 206, Content-Range start/end/total, strong ETag and actual byte count; the first 206 fixes
total/ETag, subsequent requests carry If-Range with that ETag. Reject 200, changed identity,
short slices or mismatches; cancel/revocation stops requests and removes the partial destination.
Learn size/ETag from that first 206: no remote attachment HEAD admission or dependence on it.
Empty files alone use authenticated zero-byte 200/ETag (no satisfiable range), never a nonempty fallback.
No overwrite without native consent; cancel/failure removes only the proven
new partial inode, never an uncertain user file. Viewer close preserves Download; target change
cannot replay it onto another target. Do not pass file bytes through JS/base64 or assume
custom-scheme WKDownload support. This is admitted read data, not upload staging.

Owners: Linux `app_scheme.py` header admission, `app_scheme_webkit.py` registration/
resource/cancellation, `client_runtime.py` bounded local/remote transport; Mac
`AppScheme.swift`, `AppSchemeScripts.swift`, `AppAPITransport.swift` and bridge DTOs. Keep CSP
frame/object/external-origin restrictions. Use documented native fixtures plus actual
private-display GTK and authorized Mac app-scheme venues ([Linux
handbook](../operations/linux-release-handbook.md), [Mac
probe](../../ci/jenkins/mac-native-probe/README.md#mac-1-product-app-scheme-suite)). Real remote
connectors, installed shells and non-WAV codecs still need receipts.

### Connector attachment boundary and route ownership

P1R guards ordinary HTTP GETs for exactly `/api/v1/orgs/{slug}/threads/{thread_id}/attachments/{attachment_id}`
and `/api/v1/orgs/{slug}/artifacts/{name}` (including authorized nested artifact names).
At this base only private GET is remotely allowed; artifact GET/list/upload are denied.
P1R retains those denials (no new read entry needed); guarding a byte route never admits it.
Before collection, refuse declared Content-Length >**10,485,760 bytes**; absent/false lengths
also stop at counted bound +1. Use attachment-specific `read(min(65536, remaining_bound+1))`,
coalescing fragments rather than per-line lists; validate framing/count, close/release on refusal,
and discard collected bytes. No unbounded readline before counting.
Cancellation/disconnect or revocation closes the tracked exchange and releases its slot/body.
Return HTTP **502 `{"error":"attachment_response_too_large"}`** for overflow, with localized
Download failure; a changed If-Range returning a full 1 GB 200 fails before file-sized allocation.
Today's full ≤10 MiB Downloads pass unchanged. No generic connector streaming or SSE exception.

P4 explicitly enumerates founder operations' methods/templates in `runtime/remote_access/route_policy.json`:
GET `/thread-file-capabilities`; PUT `B/{operation_id}`, `B/{id}/check/{index}`, `B/{id}/store/{index}`;
POST `B/{id}/checked`, `/finalize`, `/cancel`, `/status` (each suffix under `B/{id}`).
P5 owns POST `/thread-message-operations/{send_id}/status`; `B`/org prefixes are defined above.
P1R/P4/P5 each update policy digest/contract mirrors, including `labs/tenant_isolation/manifest.json`
and [remote contract](../agent-guides/contracts/remote-access-and-remote-jobs.md). Agent-only routes
stay denied; no broad `/threads`/wildcards. Deny-by-default, identity/device/revocation, final-hop
bearer and daemon access checks remain unchanged. These founder native operations are within seq40.
Advertise remote large-upload capability only when the connector admits all required routes;
an older connector shows **“Not available on this connection”** and retains the existing 10 MiB path.
P4 bounds new chunk-route ingress before `httpd` buffers it: ≤2 MiB actual request bytes,
bounded framing/read/count checks, two active new chunk bodies per connector; valid raw chunks
therefore pass its whole-body forwarding. Preserve exact proof-header forwarding after identity filtering.

## CLI contract and compatibility

Keep `threads compose/reply/send --attach` as the ordinary-file journey. Add `threads
attachments upload` for a standalone private upload operation and `threads attachments status`,
`threads message-status` for explicit reconciliation; `threads attachments get` streams fetch to
its destination. Existing task `attach-upload` and explicit `--shared` remain separate and
capped at 10 MiB. Probe capabilities before selecting the new protocol. New daemon + old CLI
continues old ≤10 MiB upload behavior; new CLI + old daemon uses the legacy path only for ≤10
MiB and refuses larger locally with an upgrade explanation. Never send two-pass chunks to an
absent endpoint or fall back to Shared Artifacts.

New upload reads one regular file descriptor with 2 MiB chunks twice, fstat and hashes as above;
no read_bytes or combined list of file bytes. Fetch uses 64 KiB HTTP chunks, owned `.part`
sibling, count/hash and atomic completion; no `r.content`. Set connect timeout 10 seconds, byte
read/write inactivity 120 seconds, no short transfer-wide timeout; bound by the earlier live
session/invocation authority deadline and the 24-hour custody deadline; upload and send must
both finish before authority ends. SIGINT requests cancellation and checks status once;
unconfirmed cancellation exits uncertain with original operation ID, not a success claim.
Progress to stderr: Checking pass bytes, Storing pass bytes, Finalizing, Ready, then
Sending/Sent separately; JSON result/IDs go to stdout only. Never print
invocation/session/bearer proof. “100%” is transfer completion, not message Sent.

New subcommands' exit contract: 0 confirmed Ready/Saved/committed send; 2 local
usage/unsupported daemon/size validation (including locally refused invalid UTF-8 filenames);
3 confirmed server refusal (including
content/size/quota/permission); 4 confirmed transient failure with safe explicit retry; 5
uncertain/held result (print IDs and Check status command); 130 confirmed user cancellation. An
uncertain Ctrl-C exits 5, not a misleading 130. Existing legacy commands retain their old exit
behavior unless they opt into the new file_commit path; audit `_ok`/exception mapping before
changing it. New CLI large fetch is bounded; **old CLI fetching an accepted large file still
buffers**, so help/capability warnings must require the upgraded CLI for large downloads.

Unresolved custody after ordinary or nested exceptions takes precedence: exit 5 with the
original IDs and Check status, even if another file's Begin was directly refused. Direct Begin
`upload_busy` / `invalid_metadata` keeps exit 4 / 3 only when no other custody is unresolved.
A 404 after lost transport is not proof of absence. SIGINT confirmed cancellation exits 130;
an unconfirmed send or cancellation remains 5.

## Web state mapping and ownership

Use a shared upload queue/controller for reply and New thread. Exactly one active file transfer
per composer, not five parallel 1 GB buffers. Each row holds client File, operation UUID,
original org/native-target generation, composer instance, draft ID and immutable destination.
Async results compare **all** of these before updating visible state. Closing/reopening creates
a new UI instance without erasing original-operation custody; a separate unresolved-operations
row keeps Check status available. Never clear/close a replacement draft from an old callback.
Locale changes only render copy; they do not restart uploads, playback, requests or snapshots,
and preserve focus/caret/selection.

P11a journals minimum unresolved IDs, destination and file metadata in **per-tab
`sessionStorage`**; no file bytes, message text or proofs are stored and there is no multi-tab
sharing. The 50-record limit is an admission bound: new controllers cannot start uploads at
the bound, existing records can still be updated, and no unresolved record is evicted.
Storage unavailable, read failure or write failure is `unsaved`: refuse new uploads/file sends, withdraw a new
ID before Begin/send if it cannot be saved, and warn against reloading. Restored sends cannot
**Send again** because their text was not persisted; `not_started` releases their files by
cancelling the original operation IDs, retaining uncertainty until cancellation is confirmed.
See the [web custody contract](../agent-guides/web-and-cli.md#composer-upload-queue-thr-413-p8)
for original-dialog versus detached settlement and recovery details.

| Design state | Protocol/UI meaning and permitted action |
| --- | --- |
| U01 | No selection; show no idle file-count or size-limit helper and leave no empty queue gap (THR-413 seq76/seq81). Keep capability/capacity warnings where relevant; U08/U09 still explain limits when hit. |
| U02 | Client queued; no body being read; Cancel removes only this row or cancels its existing reservation. |
| U03 | Reliable byte progress across **both** passes on one continuous bar, denominator 2×original length. Label the step clearly (“Preparing file · Step 1 of 2”, then “Saving file · Step 2 of 2”, THR-413 v2) and show the original file size; no fake “file sent” at first-pass 100%. Raw XHR upload progress where supported; otherwise server-confirmed chunk counters. |
| U04 | Unknown length/unmeasurable transport; indeterminate Uploading, no invented percentage. |
| U05 | Whole-file end-check / fsync / finalize; indeterminate Checking file. Transferred 100% still cannot send until ready Status. |
| U06 | Server Ready, original destination only; Remove cancels unsent staging, no auto-send. |
| U07 | Confirmed failed; Retry starts from zero with a new operation after original terminal result. Other Ready rows survive. |
| U08 | >1,000,000,000 local preflight or authoritative 413; clear exact maximum, no truncation. |
| U09 | Sixth selected/ref-count >5; preserve existing five. Count all private/shared refs together. |
| U10 | Confirmed org quota refusal, distinguish warning from refusal; no automatic policy change. |
| U11 | Free-disk floor/inode/ENOSPC; a confirmed disk refusal (`disk_full`, or `disk_capacity_unavailable`, which also carries disk-floor/inode denials) offers Remove only (THR-413 v2), like U10; the user may choose the file again after capacity recovers. |
| U12t | Store/scanner temporarily unavailable (`store_unavailable`, `operation_held`, `usage_unavailable`); no Ready; neutral “Try again later” copy with Retry and the selection kept, no duration promise (THR-413 v2); Retry confirms the original by Status before a new operation. |
| U12r | Secret/content refusal; fixed localized copy, retain draft, remove/reselect corrected file; no automatic replay or secret detail. |
| U13 | Cancelling request, disable duplicate Cancel/Send; wait for operation outcome rather than assuming abort means deletion. |
| U14 | Confirmed cancelled/no owned staging; Retry new UUID at byte zero. |
| U15 | Cancel result uncertain; Check status on original UUID, no retry/new send. A bound result becomes acknowledged original send, never cancelled. |
| U16 | Upload/finalize result unknown; Check status only. Ready result restores original row/destination, failed result unlocks Retry, held/unknown stays unresolved. |
| U17 | Frozen message snapshot with send UUID; block Send **and Enter**, attachment mutations and destination changes throughout sending/status checking. |
| U18 | Confirmed precommit send failure; draft and identical Ready objects survive; explicit retry with new send ID, no re-upload. New send permitted only once old attempt is terminal. |
| U19 | Send outcome unknown/checking; no second Send/Enter or changed-recipient reuse; lookup original send UUID, not upload UUID. |
| U20 | Committed receipt with exact thread/seq; clear only submitted snapshot fields/rows in the matching composer instance. Never equate transfer percentage or timer with this state. |

Lock recipient edits while preparing (U03/U04/U05/U13), unresolved uploads (U15/U16) or
sending/unknown/checking send. Correct general copy: **“Recipients are locked while files are
being prepared or their status is unresolved.” / “文件正在准备中或状态尚未确认，收件人已锁定。”** Keep the specific
prior-unknown-upload custody notice separately. Once outcomes are resolved, an allowed recipient
change releases the old Ready refs and asks for reselection under a fresh destination; never
transplant an uncertain upload. Subject/body edits after preparation are allowed until Send
freezes them; body-derived recipient changes must be validated against the captured destination
and request reselection if the audience changes. An old snapshot result does not erase later
edits.

Keep Phase 1 V01–V25 and PRD preview budgets: text 1,048,577 fetched bytes, 200,000 code
points/10,000 lines; Markdown 262,144 bytes/10,000 nodes; highlight 262,144 bytes/2,000 lines;
raster 20,971,520 bytes/40M pixels; SVG 1,048,576 bytes; PDF 52,428,800 bytes/16M
pixels/page/current +2 neighbors. Preserve exact initiating occurrence/focus, nested scroll and
draft/caret; fallback to title only if the original link disappeared. Current denial clears
stale metadata. Preview Retry and original authenticated Download retain independent custody.

## Memory budgets and measurement

These are acceptance budgets, not measured production results. Implement strict
credit/backpressure before enabling admission; socket, ASGI, framework and native queues count,
not just the application's explicit chunk variable.

| Layer | Bound / measurement contract |
| --- | --- |
| Daemon new upload path | ≤8 MiB live bytes per active body including copies (2 MiB chunk, digest/scan windows, server ingress and write buffers); two active bodies =>≤16 MiB. Check manifest ≤477×32=15,264 raw hash bytes/file; budget ≤128 KiB with Python object overhead. Snapshot ≤128 values /131,072 value bytes; carry ≤65,535; budget ≤256 KiB/active scan plus manifest. Bound live control metadata/status rows, no file-sized lists. |
| Legacy daemon path alongside it | Existing five-file RAM parser can hold 50 MiB **before copies**; give all attachment multipart admissions one global slot and require total legacy-path allocation ≤128 MiB by eliminating redundant copies. Do not claim a 16 MiB daemon bound while legacy traffic is unbounded. Enforce overall extra attachment allocation ≤192 MiB (128 legacy +16 upload +32 streamed reads +16 bookkeeping/slack). If it cannot be measured, keep large admission off. |
| Daemon downloads/send scans | 64 KiB read chunks, ≤8 MiB per application-owned stream including network queues; cap four attachment streams daemon-wide (32 MiB); one serialized send scan/org, two daemon-wide, ≤1 MiB each within bookkeeping/slack. Shared/guest paths retain bounded small-file budgets. |
| Browser upload/download | ≤8 MiB application transfer buffers per active stream; captured File references/slices, not full JS bytes. One upload and one download plus one active preview; previews retain their separate stated budgets. No service-worker caches of file bodies. |
| Native | ≤8 MiB application-owned buffers per transfer including all copies; one upload/four read slots =>≤40 MiB transport memory, separately measured native/webview/decoder RSS. Bound AsyncThrowingStream event bytes as well as its existing 32-item count; qualify engine slice retention separately. |
| Host connector | Acquire slots before body buffering/collection: two new ≤2 MiB upload bodies at ≤8 MiB each, four guarded attachment GETs at ≤24 MiB each (10 MiB collected +join copy +bounded transport/slack) =>≤112 MiB live transfer bytes. A sliced GET stays ≤8 MiB/slot; measure concurrent legacy full Downloads too. Count socket/framework copies; measure legacy multipart separately, no whole-process 112 MiB claim. |
| Preview/interaction | Reference 4-core/8 GB desktop; ≤256 MiB steady preview RSS increase, p95 app interaction ≤100ms, overlay ≤500ms, Cancel/Close response ≤500ms and owned work stopped ≤1s. After 30 normal +30 interrupted cycles, retained app memory within 20 MiB warmed baseline with no monotonic growth. Record media/OS allocations separately. |

Measure Linux process-tree RSS/PSS at 100 ms, idle/peak, 1 byte/10 MiB/100 MB/ 1 GB, concurrent
uploads/legacy multipart/stalled reads/send scans. Include GTK/WebKit children and browser
worker/native allocations, not JS heap alone; Mac uses native VM instruments plus WKWebView
children. Record build/runtime, buffer counters, network shaping and page-cache effects.
Allocation/decoder overhead is separate from live byte bounds; demonstrate a plateau as length
grows.

The optional `/api/v1/health.attachment_allocations` diagnostic measures only
Python-owned payload buffers at the explicit upload/legacy/read/send owners.
Legacy multipart includes referenced private/shared file reads and retains its
leases until admission workers actually retire after cancellation. Ordinary
cancellation/expiry cleanup counts each digest block through hashing, drops it
before the next read, and releases on exceptions and sliced cleanup returns.
See the [accounting boundary and QA comparison](../agent-guides/contracts/thread-file-uploads.md#attachment-allocation-diagnostic).
It excludes framework/ASGI/kernel queues, native internals, allocator/object
overhead and page cache. Compare its current/domain/process-lifetime peaks with
daemon RSS/PSS at the same cadence and independently measure/bound the excluded
allocations; counter availability alone does not satisfy T25 or enable admission.
The budgets above continue to include queues outside this diagnostic's boundary.

TASK-20532's synthetic matcher/digest probe: two generated 1 GB passes, 477 chunks, 15,264 raw
manifest bytes, 24 split-secret refusals and changed-chunk detection, zero file-byte writes,
23,992 KiB peak RSS, exit 0. This does not prove product HTTP/native/crash or worst-case matcher
behavior.

## Scoped feasibility receipts (TASK-20535)

Scratch only: disposable profiles, synthetic bearer, loopback servers, no product
code, live daemon, installation or founder desktop windows. Commands below ran
from dev_agent's workspace; scripts and JSON receipts are in `output/TASK-20535/`
(retrieve with task recall). One generated binary was enlarged from 200 MiB to
512 MiB to distinguish retained whole-file growth from garbage-collection cycles.
Its final SHA-256 is
`6ac89696932cc91f234f7c512237e3b5e32698510f0b586a8813a518a095f0d0`.

| Probe / command | Observed result and limit |
| --- | --- |
| P-a/P-b: `/usr/bin/python3 output/TASK-20535/browser-probe.py chrome`, exit 0; installed Chrome 151.0.7922.169 | Browser-owned Download saved 536,870,912 bytes with matching SHA-256, 256 sequential 2 MiB authenticated slices; replay 410. Navigation plus Content-Disposition works; the download attribute trial was cancelled. WAV (19,200,044 bytes, 600 s) sought to 540 s via `bytes=17268736-`, after 393,216 initial bytes; paused throughout. |
| Same command with `firefox`, exit 0; installed Firefox 161.0 | Same saved length/hash, 256 slices and replay 410. WAV sought to 540 s at the same offset after 196,608 initial bytes; paused. Used installed binary directly because snap launcher could not create its transient scope. |
| P-a memory: `chrome-receipt.json`, `firefox-receipt.json` | Sampled process-tree RSS/PSS/anonymous memory and partial destination sizes during transfer. Chrome early PSS 582.5 MiB, peak 879.8; second-half range 766.3–865.7. Firefox early 558.0, peak 757.2; second half 683.7–757.2. PSS repeatedly falls while the destination grows past 500 MiB, consistent with buffer reuse rather than retention of a complete 512 MiB representation. This supports streaming feasibility, **not** an 8 MiB live-buffer or 1 GB product PASS; substantial browser/allocator overhead still needs T25. Direct-stream/200 MiB trial receipts retain the earlier growth observations. |
| P-c: `GST_DEBUG=2 /usr/bin/python3 output/TASK-20535/gtk-probe.py`, exit 1; same with `--full`, exit 1 | Private Broadway, WebKitGTK 2.52: both short-slice and full-range control failed with FormatError/code 4 after only `bytes=0-1445` (1,446 bytes); WAV canPlayType reported maybe. No continuation/seek result; failure precedes any deliberately shortened request. P2 first qualifies the scheme/control path, not an assumed successful short-206 engine. |
| P-c fallback: `/usr/bin/python3 output/TASK-20535/gstreamer-probe.py`, exit 0 | Native random-access appsrc → wavparse → fakesink decoded the same WAV, sought directly to byte 17,280,044 (540 s), advanced to 543.0006 s; max authenticated read and observed appsrc queue both 4,096 bytes (queue cap 262,144). Decoder core only: no real sound/video output or app bridge/UI qualification. |
| P-d Mac / Safari | **NOT VERIFIED**, unavailable here. No Jenkins run. Mac probe/fallback is P3's first step; Safari is P7/P9 qualification work. |

These receipts do not cover expiry/cross-site/retirement adversaries, stalled or
concurrent product consumers, installed native Save, remote connectors, other
codecs or 1 GB product acceptance. Keep T01–T28 NOT RUN for the product.

## Sequenced delivery PRs

Original sequencing plan; the status/support table above records merged delivery.

Scores use KB `task-score-guide` (2026-11-28): effort is expected **agent-hours including
review/QA/rework**, not elapsed human days; E4=0.5–1h, E5=1–2h, E6=2–4h. Complexity sums
breadth/invariant risk/ambiguity/coordination/novelty (0–2 each, min 1). These are suggested
per-PR estimates for manager task creation, not additive program scores or authority to
implement. New behavior needs independent review and scoped QA; docs-only design needs
independent review. No maker approves, QA-certifies or merges its own work.

| PR / owner | Exact file areas / bounded result | Depends on | E / C | Docs / skills in that PR | Safe before capacity answer? |
| --- | --- | --- | --- | --- | --- |
| P0 design / dev_agent | This spec + `docs/specs/README.md`; architecture review settles contracts with scoped feasibility receipts | None | 4 /8 | This spec, index; no skill edit | Yes; docs only |
| P1 daemon reader floor / dev_agent | `runtime/infrastructure/thread_scoped_attachment_store.py` descriptor reader, `runtime/daemon/routes/threads.py` GET/HEAD, authorized shared GET in `routes/artifacts.py`; range helper in existing infrastructure attachment domain; separate guest constant in `thread_guest_files.py`; no new writers | P0 approved | 5 /6 | `docs/agent-guides/contracts/threads-and-naming.md`, `org-secrets.md` reader/send distinction; OpenAPI/route-classification mirrors where changed | Yes; read existing small files, large switch off |
| P1R connector reads / dev_agent | `runtime/remote_access/{gateway.py,forwarding.py,httpd.py}` attachment response guard, bounded receive and slot ownership above; retain explicit private GET and artifact GET denial, no HEAD; policy/digest/contract mirrors | P1; required before remote native Save in P2/P3 | 5 /6 | Remote contract, policy manifest/hostile contract mirrors | Yes; existing ≤10 MiB Download preserved |
| P2 Linux transport / dev_agent | `packaging/linux/desktop/{app_scheme.py,app_scheme_webkit.py,client_runtime.py}` first qualify short-206 media/control/seek/memory; select bounded scheme or proven GStreamer fallback, header allowlists and native Save; existing GTK/native test areas | P1 wire contract fixed; P1R before remote Save | 6 /8 | `docs/operations/linux-release-handbook.md`; no installed skill changes | Yes; feature registration gated, ordinary routes preserved |
| P3 Mac transport / dev_agent | `app/mac/Sources/{HappyRanchApp/{AppScheme.swift,AppSchemeScripts.swift},HappyRanchSupervisor/AppAPITransport.swift}`, bridge DTO owner; first short-206 probe and qualified AVPlayer fallback if needed; app/native tests and `scripts/mac_native/suite_app_scheme.py` | P1 wire contract fixed; P1R before remote Save | 6 /8 | `app/mac/README.md`, `ci/jenkins/mac-native-probe/README.md`; no live Jenkins config | Yes; gated; actual probe requires separate authorized venue |
| P4 upload custody / dev_agent | New `runtime/infrastructure/thread_file_operations.py` domain owner and `runtime/daemon/routes/thread_files.py`; explicit org schema installer + `OrgState` hookup, configuration model, `content_boundary.py` raw-chunk boundary, `org_secrets` iterator integration; shared reserve/materialize/release seam and new-operation caller; additive op/usage tables; disabled entry | P1 merged first; P0 approved | 6 /8 | New `docs/agent-guides/contracts/thread-file-uploads.md`, affected `org-secrets.md` admission text, OpenAPI/classification/API adapter; formal upload/cancel model + TLC evidence | Yes; policy has no default/activation; do not alter existing schema semantics |
| P5 send/bind/idempotency / dev_agent | `runtime/daemon/routes/threads.py`, `runtime/infrastructure/db/threads.py`, `db/attachments.py`, new send/bind side-table owner; `_admit_message` bounded scan, frozen shared generation CAS, same-transaction binding/receipt, durable delivery reuse; integrate reservation seam into all legacy/private compose and guest writers named above | P1 +P4 | 6 /8 | `docs/agent-guides/contracts/threads-and-naming.md`, `web-and-cli.md` send result/status, relevant OpenAPI/classification; formal bind/crash model + TLC evidence | Yes; no enabled large uploads |
| P6 CLI / dev_agent | `cli/client/client.py`, `cli/commands/threads.py`, CLI parser/help/docs; streaming upload/get and status, explicit shared compatibility | P4 +P5 | 5 /6 | `docs/manual/pages/04-reference/` thread command page, thread-file contract; canonical bundled `runtime/skills/bundled/thread/SKILL.md` only if its fetch/upload instructions change (never materialized `.agents/.claude/skills`) | Yes; capability-gated, server stays off |
| P7 loopback browser transport / frontend_engineer | New `web/public/attachment-stream-worker.js` first-party worker with root control and narrowly matched resource requests; new `web/src/lib/attachmentTransport.ts` owner and API adapter; CSP/resource serving only where required, NativeBridge registration adapter; no cookie path | P1; native path needs P2/P3 | 6 /8 | `web/ARCHITECTURE.md` transport ownership; new focused browser delivery contract linked from web guide | Yes; registered loopback transport, large admission off |
| P8 upload queue + New thread/reply / frontend_engineer | `web/src/features/threads/ThreadsPage.tsx`, `web/src/shared/threads/NewThreadDialog.tsx`, new thread upload controller, `web/src/lib/api/threadFiles.ts`, en/zh-CN keys; U01–U20 and original-operation custody | P4 +P5; P7 transport interface fixed | 6 /7 | `docs/agent-guides/web-and-cli.md` composer behavior and frontend acceptance mapping | Yes; UI capability false until server enabled |
| P9 viewer/media/Download / frontend_engineer | `web/src/features/threads/AttachmentViewer.tsx`, `lib/api/artifacts.ts`, `lib/attachmentPreview.ts`, en/zh-CN viewer keys; no full media Blob, bounded Range, paused intent, focus/link/scroll retention | P1 +P7, P2/P3 for shells | 5 /7 | Browser delivery contract and supported-format help; no new codec promise from extension alone | Yes; preserve existing small Download |
| P10 policy activation source / dev_agent | Existing org config/settings admission plus private usage service/config validation; approved exact limit/warning/policy/floor; persisted usage epoch and health warning; new large-upload off switch remains default false | Founder capacity answer +P4/P5 mixed-writer seam verified; no invented defaults | 5 /7 | `runtime-and-configuration.md`, private storage/operations contract and exact approved ruling; no expiry policy unless separately approved | **No** for settled values/activation; dormant config mechanics belong to P4 |
| P11 integration/docs/acceptance / dev_agent, frontend_engineer for web-owned changes | Only missed wiring in named preceding areas, API/schema parity, existing private fixture/native probe suites and ordinary daily Product E2E cases under existing policy; no new E2E trigger; reader-floor/rollback package | P2/P3/P5/P6/P8/P9/P10 | 6 /8 | Update this spec status, `docs/specs/README.md`, web/CLI/operations support matrix and affected canonical skills; evidence links | Source checks yes; enablement/done claim **no** until all gates pass |

P1 is the first implementation PR; P1R follows it before remote Save. P2/P3 may proceed in
disjoint native files after P1. P4 owns the enumerated capability/upload policy entries, bounded
connector chunk ingress and shared schema/config/API integration; P5 owns send-status entries.
P6/P7 use disjoint CLI/browser areas
after fixed contracts. Serialize P8/P9's shared catalog/API files and threads.py edits in P1/P5.
Each PR updates its maintained behavior docs; source delivery includes no deployment/restart,
auth relaxation, new dependency or live policy change.

Follow `test-authoring-evidence-gate` for changed tests: behavior, reachable regression,
independent oracle, coverage overlap and attributable fail/pass. Use documented
real-code/native/browser venues; retired Python/Web suites stay retired, general integration
stays skipped, Product E2E remains daily only. Required lint/static checks, local
`scripts/local_ci.sh all`, normal hooks and independent review/QA remain. Lifecycle PRs include
bounded TLA+/TLC evidence under `docs/specs/formal/thread-files/`, without a new CI gate.

## Finite acceptance cases

Combined product acceptance remains **NOT VERIFIED**; scoped component receipts do not certify
this matrix. Levels: D=private real-domain fixture, H=real
HTTP against a disposable dev daemon, B=real browser, N=actual native app, C=real CLI, M=bounded
model/TLC. Existing static lanes prove source properties only. New private fixtures/commands
must first be documented by their implementation PR; this table does not invent a currently
callable test suite. Use synthetic secret values only and content-free logs. Record exact
build/head, fixture length/hash, request/status, operation/send IDs, venue/browser/OS and
resource peaks. Rejected secret evidence includes **no content or secret detail**.

| ID / requirement | Precondition and action | Observable result / independent oracle | Level and venue |
| --- | --- | --- | --- |
| T01 A03/A04/A11 done-test | Configured capacity/floor; materialize and actually read exact 1,000,000,000-byte fixture; app attach → Ready → send → Download | One message, private thread row/path; source and downloaded SHA-256 equal; no Shared Artifact generation/row/file. Both composers and founder browser/GTK/Mac direct+remote plus ordinary agent/API paths. | B/N/C/H; authorized dev app, GTK and Mac probe |
| T02 A03 byte limits | 999,999,999, exact 1 GB, +1, 0,1 byte; honest, absent and false lengths; malformed/truncated chunk framing | First two accepted given access/capacity; +1 fixed 413 with exact max, no Ready/file publication. Zero valid empty text; empty media invalid preview, no underflow. Count actual bytes, not sparse-file stat only. | D/H/C; disposable daemon |
| T03 A04 counts/compatibility | Five files (including private +shared mix), sixth, duplicate names/op IDs; existing shared/task/guest upload paths | Five retained; sixth/duplicate op refused; duplicate names independent. Shared/task/guest keep 10 MiB and guest aggregate/cache limits. Zero-file/legacy-only sends keep existing shapes and need no file_commit. | D/H/B/C; private fixtures +dev app |
| T04 A07 secret boundary | Available snapshot; synthetic secret at every offset spanning network/256 KiB matcher boundaries, one-byte/UTF-8/multiline secrets; all MIME | 409 fixed content refusal; before/after filesystem/DB business snapshot unchanged, no file/spool/attachment allocation; control reservation eventually released, no refusal content/audit. Existing matcher independent oracle. | D/H; real matcher +file-write observation |
| T05 A07 snapshot race | Add/Replace/Delete during check, store, finalize and before send; unavailable vs truly locked vs retained usable key | Original-upload snapshot semantics exactly as table; fresh send rescans and refuses new matches before bind; unavailable new admission 503; documented locked gap honest; old sent download unaffected. | D/H; isolated synthetic secret store |
| T06 protocol identity | Reorder/gap/parallel chunks; exact and divergent duplicate, duplicate checked/finalize, source modification between passes | No append on exact replay; exact same Ready attachment on finalize replay; divergent/reordered data refused, no unchecked write or retarget. Whole length/hash catches change. | D/H/C; fault proxy +source descriptor |
| T07 A05 slow link | founder at 10 Mbit/s/100ms RTT, >30s; agent five-file loopback estimate/measurement within 1800s and actual remaining lifetime; timeout/end during store/send; 120s inactivity/24h custody | Both passes complete without short whole-transfer timeout; inactivity/absolute deadlines expire as specified; status polls do not renew; progress names passes; ended agent authority never publishes and staging is cleaned/accounted, not extended. | H/B/C; dev fault/shaping venue +controlled clock D |
| T08 A06 queued/inflight Cancel | Cancel before check, midcheck, midstore, finalize and Ready; Retry after confirmed result | No second message/attachment; exact owned staging removed or honest held; other Ready files/draft survive; Retry fresh ID, zero bytes. Directory and journal census proves no unaccounted orphan. | D/H/B/N; fault injection +real app |
| T09 A05/A06 unknown result | Drop after checked/finalize/message COMMIT before response; Check status during each stage | Same attachment/message IDs recovered; U16/U19 blocks Send/Enter while checking; no automatic resend, no duplicate DB message. Delayed original request also cannot create a second message. | H/B/C/N; disposable proxy and exact DB oracle |
| T10 crash windows | Crash at **each row** in crash table; cold start with/without proven exclusive lock | Recovery follows table, at most one bound message; committed files never deleted; known unsent staging compensated, unproven inode held/accounted. No chunk resume after restart. | D/H/M; disposable process, no live host daemon |
| T11 deletion safety | Replace/symlink/hardlink staging, add message ref concurrently with cancel, remove proof/receipt | Cleanup refuses uncertain object; sent/replaced file byte hash untouched; held usage visible. Model explores bind/cancel/recovery interleavings. | D/M; no-follow fixtures +TLC |
| T12 capacity | Unconfigured/off switches, at/exact/+1 limit, warnings, small-file exception/hard policy, two orgs plus new, legacy multipart/standalone/private-compose and guest writers race the final reservation; old private/guest bytes and writer crashes | Large off until configured; exactly one safe allocation when capacity only fits one; warning/refusal correct, legacy counts once, no cross-org double spend; small exception not called hard cap; every private writer reserves/materializes/releases once, crash leftovers counted without a DB writer across network transfer. Accepted reads remain available. | D/H; two-org fixtures |
| T13 disk/inventory failure | Floor exact/+1, inode exhausted, ENOSPC/short write/fsync/COMMIT errors, >100k/incomplete/unsafe inventory | Refuse/hold with truthful capacity result, no Ready partial, reservations never discounted on uncertainty; reads continue where identity valid. | D/H; disposable filesystem/fault venue |
| T14 A10 ranges | Full, prefix/middle/suffix/open-end, last byte, invalid/multiple/out-of-bounds/huge header, empty; HEAD | Exact 200/206/416 headers and byte comparisons to source slices; HEAD body empty. Seek uses offset, not discarded preceding bytes. | D/H/C; streaming client with read counters |
| T15 A10/A12 identity | If-Range exact/mismatch/weak; unexpected source replacement; malicious 200 to bounded Range | Correct 206 or standard 200; client consumes only budget +1 before abort on 200; no stale source splice, no full Blob. | H/B/N; fault server +network/memory capture |
| T16 A12 access | Missing bearer, wrong org/thread/op/actor, nonparticipant, missing/expired/consumed/wrong-purpose invocation; revoke between reads; paired connector allowed founder route/method matrix and denied wrong methods, attachment HEAD, artifact GET/list/upload, agent-only/unknown routes | Denial without unauthorized metadata/content; ended task sessions and consumed invocations read only their exact immutable actor/proof-bound operation/send receipt; cannot new-upload/send/fetch with consumed proof. Each new range and long-stream checkpoint rechecks; connector identity/device/revocation, final-hop bearer and daemon checks unchanged. | D/H/C/N; synthetic principals +real connector |
| T17 A06/R1/R2 custody | Close/reopen draft while upload/send unknown; actual recipient edit, org/thread/native target switch, late callbacks | Original custody retained; no changed-audience reuse; no callback clears/closes replacement draft; corrected recipient-lock copy during active and unresolved work in both locales. | B/N; connected real composers |
| T18 R1/U17–U20 | Press Send/Enter repeatedly during sending/unknown/status checking; confirmed send failure then explicit retry | One message; immutable snapshot; Ready object IDs reused without reupload after failure; 100% transfer never Sent. Terminal original proof required before corrected new send ID. | B/H/N; request counts +DB messages |
| T19 A10 done-test media | Large qualified MP4 fast-start/tail-moov, VP8/Opus WebM, MP3 CBR/VBR, PCM WAV; Play, 10/50/90% seeks; two rapid seeks paused | Actual media plays/seek, no preceding 90% or full 1 GB download; ≤8 MiB initial metadata; paused seeks and late callbacks remain paused; unsupported tracks truthful. Measure per claimed browser/shell. | B/N; Chrome/Firefox/Safari +GTK +Mac local/remote |
| T20 A11 original Download | 1 GB, Unicode/quotes filename, unsupported/unsafe/preview-error source, user cancel/disk-full, viewer close; remote Save ETag change/full-200, short/mismatched slice, midread revocation | Exact saved checksum/count; sequential ≤2 MiB validated remote 206 slices written before next; oversized full-200 refused by connector with fixed 502 before collection (absent/false lengths counted), no file-sized allocation; failure/cancel/revocation removes only owned partial. Viewer close preserves handed-off download; no deletion of prior/uncertain user file. | B/N/C; real destinations/native dialogs +connector fault server |
| T21 A12 browser custody | Loopback SW restart; live page registers Download then missing clientId, replay, 30s expiry, wrong source/ETag, cross-site Fetch Metadata; media wrong clientId; retire page/target | One matching Download consumes registration with existing bearer/access checks; replay/expiry/cross-site refused. Media repeats ranges only for owning client until retired. No SW means honest unavailable result, no HTTP-LAN support change. | B/H; current Chrome/Firefox/Safari |
| T22 native transport | First short-206 control/codec/continuation/90% seek probe, stalled consumer, repeated slices, navigation/target retirement; native full Save >128 MiB local/remote; old connector and new route policy | Select proven short-206 or named native-player fallback; bounded bytes/engine/connector memory, webview+document/target registration ownership; native Save bypasses webview; first 206 supplies size/ETag without remote HEAD, no target replay. Only admitted routes expose capability; old connector gives connection-unavailable state, legacy ≤10 MiB works. | N; private Broadway GTK +authorized Mac app-scheme venue +real connector |
| T23 A14/A17 old sources | Private historical IDs; shared names pinned/unpinned/missing metadata; shared expired/deleted/replaced/pending states; replace unpinned G1 with G2 between scan and commit; disable writer/preview | Same historical source/lifecycle, no migration/renewal/substitution; old shared attachments open; new send pins scanned generation/hash/identity or refuses/rescans on CAS mismatch, never binds unscanned G2. Accepted large private Download works with switch off and reader-floor rollback. | H/B/N/C; seeded legacy DB +reader-floor build |
| T24 CLI | New/old client-daemon pairs, short/long source, source mutates, SIGINT with confirmed/unknown cancel, fetch failure | Bounded chunked upload/fetch, progress/stdout contract, declared exits; >10 MiB old-daemon refusal no shared fallback; new daemon accepts legacy small path. | C/H; actual CLI processes |
| T25 A15 memory done-test | 1/10MiB/100MB/1GB, two upload clients +legacy multipart +four slow downloads +send scan; connector newline-free, missing/false-length and oversized full-200 responses; cancel/revoke stalled remote reads | Logical byte budgets including connector two-upload/four-read slots enforced, RSS/PSS plateau documented; no 1 GB allocation; admission slots refuse excess before body buffering, guard/partial cleanup releases slots on cancel/revocation. Counter and OS measurements agree within explained allocator overhead. | H/B/N; profiler/shaping dev venue +connector process |
| T26 A08/A09/A13 previews | Existing PRD byte/line/node/pixel budgets at −1/exact/+1, hostile Markdown/HTML/SVG/PDF and codec negatives | Bounded fetch/decode and safe fallback, no external requests, active HTML only in the isolated Thread detail document (THR-458), original Download unaffected. | B/N; Phase 1 fixture matrix +network capture |
| T27 A01/A16/R3 | Both entry points/repeated occurrences, focused Markdown link, async/error/locale redraw, nonzero nested scroll; Close/Esc | Exact focus/reading/thread position and draft/caret retained; no stale title fallback when link remains; modal trap incl Shift+Tab, inert background. | B/N; 1440×900 and 390×844 EN/zh-CN light/dark 200% +screen reader |
| T28 A15/A16 | 30 play/seek/open/close plus 30 interrupted cycles, reduced motion, locale changes while uploading/playing | Cleanup within timing/memory bounds; no live owned worker/URL/handle/request after close except explicit Download custody; no locale-triggered mutation or replay. | B/N; process/heap/handle profiler +requests |

## Review handoff and remaining evidence

Implementation status above reflects the integration branch through P11a. Review
original-snapshot admission, historical receipt-only proofs, frozen shared selection, every
private writer's reservation seam and native fallback qualification. Capacity is approved and
seeded for fresh orgs; Mac P3 remains open. Source merge does not activate uploads or certify
product acceptance. Scratch receipts above are mechanism observations only.

Scoped actual 1 GB CLI and browser upload/Download receipts exist in the P6/P8 handoffs;
combined T01–T28 product acceptance remains NOT VERIFIED. Remaining evidence includes concurrent
product daemon RSS, worst-case matcher CPU, combined crash/ENOSPC/schema rollback,
installed/native/remote delivery, Mac/Safari, non-WAV codecs, screen readers, deployment and
backup. None of T01–T28 is certified by this docs update.

## Web UI v2.0 (THR-413 seq106, 2026-12-11)

The attachment UI follows the Thread attachments v2.0 design handoff. Server,
API, storage, limits, preview budgets and access rules are unchanged.

- **Composer.** The upload queue, the input and its controls render as one
  group (reply composer) or one bordered group in the New thread Attachments
  field. Rows are hairline-separated, at least 56 px, and quiet when ready.
  The filename opens a Details disclosure: full name, exact bytes, type,
  step detail ("Step n of 2 · a of b bytes confirmed in this step") and, for
  a quota refusal, used / set-aside / this file / limit bytes.
- **Progress (U03).** "Preparing file · Step 1 of 2" then "Saving file · Step 2
  of 2" with "Preparation n%" on one continuous 4 px bar (confirmed work ÷
  2 × file bytes); the size column shows the original file size; the final
  check is an indeterminate "Checking file…" state.
- **Storage failures.** `store_unavailable` / `operation_held` /
  `usage_unavailable` (and `upload_busy`) render as neutral temporary
  unavailability with Retry and the selection kept; the copy promises no
  duration ("Try again later"). Confirmed `attachment_quota_exceeded` and
  disk refusals (`disk_full`, `disk_capacity_unavailable`) offer Remove only. Unknown outcomes offer Check status only.
- **Entries.** Message chips middle-truncate and keep the suffix and
  extension; the Attachments list wraps the full name and adds type · size
  (· Shared with org) and the sender line (agents by canonical identity,
  guests by their seat label). Shared Artifacts draw a shared glyph.
  Accessible names carry full name, type, size and scope; the sender line is
  the list entry's accessible description.
- **Thread detail viewer (THR-458).** The first row holds the truncated name,
  Full screen for previewable files, permitted Download and Close (44 px targets).
  When space is tight, keep a visible ellipsis and the complete extension.
  Shorten the visible stem so the title stays clear of the action buttons
  and their focus rings.
  The second row holds private scope, type, size and Details. Details holds the
  full name, exact bytes, MIME type, access and format help. Expand the same
  dialog using native full screen with a window fallback. Exit or one Esc
  returns to the mounted preview. Preserve the current page, zoom, pan,
  reading position and playback through every resize in both directions.
  In a positioned or scaled HTML document, repeated End presses or jumps
  to the last section must stop at the same content edge on both axes.
  Preserve the latest deliberate position through late resizes, even when
  a breakpoint changes scale or a scrollbar appears or disappears. Keep
  the final line visible on return and honor subsequent movement.
  A backdrop press must leave focus inside the open viewer, including
  on the Full screen button when it has focus after Exit or Esc.
  Close or a separate normal Esc, including from a focused HTML field,
  restores opener focus and keeps the transcript, rail and draft intact.
  The transcript preserves the reader's place and follow state while the
  preview is open, even at the top where there may be no range marker.
  A pane's marker can outlast the dialog after a resize. Only once both
  are gone may the transcript remeasure the real end and catch up for a
  reader who was following. Respect scrolling during release and keep
  earlier messages in place for a paused reader.
  Explicit .html and .htm files have a self-contained file notice under the
  metadata and a 1 MiB raw limit. Withhold the file unless isolation through
  interaction is assured. Only the verified opaque browser document may
  receive one complete file. Both desktop Main viewers stay frame-free.
  Preserve the original Download subject to existing access and transfer
  rules. See the
  [viewer contract](../agent-guides/features-and-invariants.md#thread-attachment-viewer-thr-413-phase-1)
  for completeness, error priority and recovery.
- **Shared Artifacts retention.** One compact row "Shared with org · Kept until
  …" with Retention details and Renew…/Restore…; the explanation and the
  existing renew/restore forms open in a bounded panel (the whole retention
  section is capped at 45% of the viewer and the panel scrolls inside it, so
  the reading region keeps its space). With Details open, both panels share
  the space below the header and scroll independently. Keep the form values,
  preview and Retry reachable without moving the header. Never shown on private
  thread files. Renew/Restore availability is unchanged from THR-417: the
  row adds no Renew where none existed (`noExpiry`), and a pending-policy file
  without a deadline (`pendingNoExpiry`) keeps Renew; no hold state is
  invented.
- **Reselect.** When New thread recipients change after files settled, the
  released files are named in the notice ("Recipients changed, so files
  prepared for the earlier recipients need to be chosen again: {names}").
- No routine limit helper text appears anywhere (founder THR-413 seq76).
