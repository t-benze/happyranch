# Large private thread attachments

Status: **proposed design, no implementation or release claim**. Owner: Engineering,
THR-413, root TASK-20531; design TASK-20532. Source baseline:
`6e0829fffaae666207b141729745e36d7f379c8f` (fresh `origin/main`, 2026-12-04).

## Decision and release gates

Use a two-pass, sequential, 2 MiB chunk protocol. Check the entire file against
one org-secret snapshot without writing file bytes to disk; remember chunk
hashes. Then accept the same chunks again, verify each complete chunk against
its checked hash **before** writing it. Finalize into private staging. A separate
idempotent message transaction binds at most five ready files to the real thread.
Keep the existing ≤10 MiB request paths for compatibility. Do not increase their
multipart RAM limit or the shared, task or guest limits.

This preserves whole-file admission before the first file write, with bounded
memory, at the cost of twice the upload traffic. It does not solve every delivery
environment: bearer-only authentication plus plain-HTTP LAN browser origins has
no general, portable, bounded-memory media/Download path identified here. Secure
browser origins can use a service worker; both native shells can use their
existing authenticated transport with document-bound resource registration.
Neither path is qualified yet. **Capacity policy and plain-HTTP browser delivery
are independent release gates**, not tacit scope reductions.

The founder approved private storage, inclusive **1,000,000,000 original bytes**
per ordinary file and five files/message (THR-413 seq40 accepting seq38). This
covers founder browser/native/API and enrolled-agent CLI/API compose/reply/send.
New ordinary app selections leave Shared Artifacts; existing references and
explicit `--shared` keep their source, generation, access and retention semantics.
There is no migration, automatic sent-file deletion, cross-session upload resume,
Office/archive/live-HTML preview, gallery, new public URL or new dependency here.

| Gate / founder-reserved question | Recommendation and costs |
| --- | --- |
| Private capacity and retention (seq43 unanswered at design admission) | Configure 50,000,000,000 bytes/org, warn at 40,000,000,000; above the total refuse only new files **over 10,485,760 bytes**; configure a shared-filesystem free-disk floor; no automatic deletion. These are proposals, not defaults. This protects small correspondence but is a large-file ceiling, **not a hard physical total**: small files can continue growing until the disk floor. A hard total bounds all growth but can stop ordinary small attachments; automatic expiry reclaims space but risks losing history and needs a separate deletion design; more storage/backup costs money. Founder must select values and semantics before enablement. |
| Ordinary browser on a plain-HTTP LAN origin | Recommend an approved secure browser-origin path, retaining bearer, participation and native remote checks; no change is made to deployment or bootstrap here. HTTPS/loopback delivery needs operator/topology work and browser qualification. Retaining arbitrary plain HTTP requires a separate founder-approved access design (for example a narrowly scoped session credential with CSRF/origin controls); it changes credential custody/access rules and is **not authorized** by this spec. Do not ship a cookie, URL bearer, signed URL, whole Blob or a silent browser exclusion to hide this gap. |
| Secret check, desktop coverage, maximum size, other stores' limits | No change requested. If bounded checking, native delivery or browser custody cannot meet the contracts below, return that concrete gap to the manager/founder; do not waive it. |
| Backup / recovery expectations | No scheduled private-file backup was established by the checked sources. Recommend an explicit operator-owned backup/recovery decision before promising durability. A 50 GB full copy adds up to 50 GB per retained full backup per org; five maximum files add 5 GB per message, before copies. No backup job, spending or production change is authorized. |

Every intermediate main is releasable with `large_thread_uploads_enabled=false`.
Admission additionally requires explicit valid org capacity configuration and
complete usage reconciliation. A separate off switch stops **new large** uploads;
it never disables status, streaming reads, sends of already-ready files or access
to accepted large attachments. Rollback means this switch or a reader-capable
release; an arbitrary pre-feature binary is not a supported 1 GB reader.

## Sources and verified current behavior

Read the source documents rather than treating their old pending decisions as
current authority. Under `<runtime>/orgs/happyranch/workspaces/product_lead/output/`,
the source files are `TASK-20041/attachment-viewer-prd-v1.0.md` (R1–R6/A01–A17),
`TASK-20202/attachment-design-review-v1.0.md`,
`TASK-20240/attachment-design-review-v1.1.md` and
`TASK-20292/attachment-design-review-v1.2.md`.
These are runtime workspace sources, not repository-shipped documents. F1 was
subsequently settled by seq40.
The untrusted shared design ZIP is
`THR-413-20261130T130157Z-happyranch-attachments-v1.2.zip`, SHA-256
`8f487f04a9b44f60724a3773dd12ca49bd3a095e458c8ad5f50b4c16c2096c4f`.
It was inspected and safely unpacked into an empty task scratch directory
(29 entries, 462,027 expanded bytes); nothing in it was executed. Its JS is a
state mock, not an implementation. U01–U20 below use its exact state meanings.

Current contracts: [content admission](../agent-guides/org-secrets.md#content-admission),
[Shared Artifacts](../agent-guides/contracts/shared-artifacts.md),
[web/CLI and native transport](../agent-guides/web-and-cli.md),
[test policy](../agent-guides/contracts/ci-and-testing.md).
All behavior described after this inventory is **required future behavior**.

| Consumer / source at the pinned base | Current observation and consequence |
| --- | --- |
| `runtime/daemon/content_boundary.py:118` `MemoryMultipartParser` | At most five 10 MiB files in RAM before admission, no disk rollover. Raising its constant would create multi-GB RAM exposure. |
| `runtime/infrastructure/thread_scoped_attachment_store.py:13` | `put(bytes)` / `read()->bytes`, 10 MiB limit, same-directory temporary replace, no private aggregate quota. Guests import the same limit: separate limits before changing ordinary uploads. |
| `runtime/daemon/routes/threads.py:305` `_admit_message` | Each referenced file is read with a 10 MiB +1 cap, rechecked under command admission; send must change too. `get_thread_attachment:3346` reads a full file and returns `Response`; no Range. List/GET require bearer, explicit actor and invocation/participation for agents; upload currently checks bearer and participation without invocation. Do not describe upload as already having the stronger proof below. |
| `threads.py` compose/multipart, `runtime/infrastructure/db/threads.py:283` | Agent compose already supports private multipart in its composite transaction. `compose-as-agent` validates active task ownership/session, excluding recovery sessions. This does not solve pre-thread browser upload custody. |
| `web/src/features/threads/ThreadsPage.tsx:850`, `web/src/shared/threads/NewThreadDialog.tsx:181` | Ordinary founder selections call `artifactsApi.uploadArtifact`. `web/src/lib/api/artifacts.ts` buffers Blob; `features/threads/AttachmentViewer.tsx:138,294` creates media object URLs from a full Blob. |
| `runtime/daemon/auth.py`, `routes/auth.py`, `web/src/lib/api/client.ts` | Router uses bearer; localhost-only bootstrap returns it to the SPA; no attachment cookie/session alternative. Browser API sends Authorization. Native shells inject their own selected target's bearer. |
| Linux `packaging/linux/desktop/{app_scheme.py,app_scheme_webkit.py,client_runtime.py}` | Request body cap 64 MiB; JS byte adaptation and native `bytearray` make copies. Remote non-SSE responses cap at 128 MiB. Range is allowed, **If-Range is absent**; selected target and request-ID headers are mandatory. An element URL alone cannot satisfy these. |
| Mac `app/mac/Sources/HappyRanchApp/AppScheme.swift`, `HappyRanchSupervisor/AppAPITransport.swift` | Whole request `Data`, 64 MiB admission; remote HTTP parser caps non-SSE at 128 MiB. Local response delegate emits chunks, but `AsyncStream` ownership still needs explicit backpressure. Same target/request-ID issue; no media URL shortcut is already proven. |
| Native CSP in `app_scheme.py:30` / `AppScheme.swift:194` | `default-src 'none'; script-src 'self'; connect-src 'self'; img-src 'self' data: blob:; media-src 'self' blob:; ... frame-src 'none'; object-src 'none'`. No worker-src is declared. Browser daemon source search did not establish a separate attachment CSP; qualify actual served headers. |
| CLI `cli/client/client.py:221,269`, `cli/commands/threads.py:639` | Upload file object through legacy multipart; GET uses `r.content`, then `write_bytes`. Compose has multipart; explicit shared remains shared. HTTP client default timeout is 30 seconds, not proof of a transfer-wide deadline. |
| `runtime/infrastructure/db/thread_guests.py`, `thread_guest_files.py` | Guest upload reads at most 10 MiB +1; guest fetch opens a stream and copies 64 KiB chunks into guest cache subject to its existing size/cache/read-scope checks. No large guest promise. |
| Agent prompts / forwards / exports | `runtime/daemon/thread_runner.py:256` renders attachment **metadata**, not bytes (private reference presentation needs accurate IDs); `cli/thread_forward.py` quotes text with a 4 KiB bound and does not copy files. The thread route/CLI sweep found no binary thread-export endpoint. Shared reference resolution is metadata-only. These are not hidden 1 GB readers. |

Read-only host observations, 2026-12-04: `df -B1 / /tmp <runtime>` returned
885,126,078,464 available bytes on the runtime filesystem; `findmnt -T /tmp`
reported tmpfs. `free -b`: RAM 98,442,657,792 bytes, available 64,573,935,616;
swap free 40,960 of 8,589,930,496 bytes. A no-symlink `*/attachments/*` size census
found 205 files /181,280,488 bytes (`danze`), 5/5,376,589 (`family`), and
640/208,110,987 (`happyranch`), total **394,768,064 bytes**. This is an observation,
not a quota reconciliation or proof of backup absence. Searches of checked
`scripts/`, `deploy/` and operations docs did not establish a scheduled private
attachment backup. No live store, database or configuration was modified.

## Upload operation and wire contract

The proposed base is `/api/v1/orgs/{slug}/thread-file-operations` (`B` below).
Other new endpoint paths below are relative to `/api/v1/orgs/{slug}`.
Operations are random UUIDs chosen by the client **before** its first request;
they are idempotency identifiers, never credentials. One operation is one file,
bound immutably to org, permanent actor ID, proof origin, destination and
composer/draft ID. A duplicate filename creates a different operation. A retry
after a confirmed failed/cancelled operation uses a fresh ID and starts at zero.
No request may change destination, file metadata or owner on an existing ID.

All control JSON is UTF-8, ≤64 KiB, objects closed with `extra=forbid`; no coercion
of Boolean/string lengths, duplicate keys, NaN, unknown versions/fields or
unbounded arrays. IDs use server-validated UUIDs/existing ID grammars. Filename
uses current 200-character validation; MIME ≤255 ASCII bytes, normalized as
today, never trusted for rendering. SHA-256 is 64 lower-case hex. Sizes/indices
are nonnegative JSON integers. Request headers ≤16 KiB. Chunk content encoding
must be identity, MIME `application/octet-stream`; no multipart/base64 or
automatic decompression. Control metadata and file bytes are independently
scanned; do not join unrelated metadata fields into a synthetic match.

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

States are `checking → storing → finalizing → ready → bound`, with terminal
`failed`, `cancelled`, `expired`; `cancelling` serializes cancellation, and
`held` retains uncertain filesystem custody/accounting. All mutations serialize
on the exact operation; cancellation is a state transition, not a second writer.
One request body per operation, two active chunk bodies per daemon, one per org;
extra work gets 429 `upload_busy` plus `Retry-After`, without reading a body.
There are at most 20 live operations/org and 100/daemon, including ready rows;
per-actor at most five. Before clean admission only two operations can retain
scan state; others are client-queued, not server-buffered.

Status/error HTTP mapping is closed: 400 `invalid_request`/`invalid_order`;
401 `authentication_required`/`proof_invalid`; 403 `not_participant`/
`operation_owner_mismatch`; 404 `operation_not_found`; 409 `operation_conflict`,
`chunk_conflict`, `source_changed`, `proof_consumed`, `thread_not_open`,
`operation_not_ready`; 410 `operation_expired`; 413 `attachment_too_large`
(`max_bytes=1000000000`), `attachment_quota_exceeded`; 422 `too_many_attachments`/
`invalid_metadata`; 429 `upload_busy`; 503 `store_unavailable`,
`large_uploads_disabled`, `capacity_unconfigured`, `usage_unavailable`, `disk_capacity_unavailable`,
`operation_held`; 507 `disk_full`. Other Error members are null/false unless
specified: retryable true only for busy, unavailable and disk errors after
status confirms no uncertain effect. Existing native no-target/busy/target-change
envelopes keep their existing meaning. Secret refusal is fixed 409
`org_secret_content_refused`, no-store, not an upload success or automatic retry.

### Ordering, proofs, lengths and deadlines

Every call needs the existing daemon bearer. Founder retains founder authority.
Task agents revalidate enrolled identity, active task ownership, exact active
session and recovery-session exclusions at **each** mutation. Reply agents
revalidate the exact pending invocation, allowed purpose and thread participation
at each mutation, including after body read before accepting a state change.
Existing-thread task sends also recheck participation and existing send gates.
Compose operations bind validated intended recipients, never create an empty
public thread to obtain an ID. Operation IDs do not substitute for these checks.

An upload never consumes, extends or refreshes an invocation token. If it expires,
times out, is declined/consumed elsewhere, or the session ends, the next mutation
refuses; no “upload lease” extends authority. Cancel/status may authenticate the
**original** invocation row after consumption to return only this operation's
receipt or remove never-bound owned staging, with current bearer and participant
check; they grant no new write/read-content authority. This is a narrow receipt
lookup, not a weakening of the existing attachment GET or reply validator. If a
new invocation/session is needed, cancel/expire the old unsent operation and
start over. After successful send, the same proof can look up its exact receipt
despite token consumption. No blanket consumed-token acceptance.

For a duplicate chunk, compare length and hash of the **entire** duplicate with
the recorded current-pass hash; exact replay returns current Status with no
append or counter change. Different bytes invalidate the operation as
`chunk_conflict` (or `source_changed` in pass 2); old checked bytes are never
silently replaced. A gap, parallel request or wrong phase refuses. During pass 2,
recheck duplicate bytes against the pass-1 manifest, including the last chunk.
After restart no chunk retransmission/resume is accepted.

The server counts actual bytes, including the first byte beyond the allowed
total. Truthful oversized Begin or body Content-Length refuses before read.
Without length or with lies: stop at chunk cap +1 or total cap +1; refuse and
discard. HTTP truncated/contradictory framing is invalid, never EOF success.
Client-declared small file cannot hide trailing bytes: checked requires actual
EOF, exact declared size when present and whole digest, and no accepted later
chunk. Unknown size reserves the full 1 GB, with at most 477 chunks; a full final
chunk is sealed by EndCheck. A 1,000,000,001-byte file cannot pass by omitting its
last byte and asserting the original digest. A malicious caller deliberately
uploading a different ≤1 GB prefix is simply uploading a smaller file; the server
cannot know untransmitted source bytes.

Use a 120-second **byte inactivity** timeout, refreshed only by actual network
progress, and a 24-hour maximum operation lifetime. Status polls do not extend
it. Check/scan workers report internal progress so CPU work does not masquerade
as network inactivity. No 30-second whole-operation timeout. Ready staging has
the same explicit 24-hour expiry from Begin; clients display it. At 10 Mbit/s,
two passes of 1 GB need at least 1,600 seconds (~26m40s), versus 800 seconds for
one pass; at 1 Mbit/s ~4h27m, excluding RTT/scans. Five serialized files at
10 Mbit/s need ~2h13m. 954 chunk calls/file add ~95 seconds at 100ms RTT before
control calls. A slower link reaching the absolute deadline fails honestly;
changing that bound requires evidence, not an implicit resumability promise.

### Secret admission and changing source files

Begin selects one immutable `Snapshot` through existing `snapshot_for` after
auth and validates authored metadata under it. The whole logical upload uses
this **same** snapshot for check, store and finalize; store/finalize verify
checked byte identity rather than silently switching snapshots. Every file is
one matching stream across all network chunks: retain at most `max(value_len)-1`
bytes (≤65,535), feed `Snapshot.contains` an iterator that includes carry plus
new data, and advance carry exactly once for a new chunk. Separate calls to
`contains((chunk,))` without carry are incorrect. Matching remains exact UTF-8
substring at all nonempty lengths, any MIME, no transformations. Work runs off
the event loop with a bounded worker queue and cancellation points.

Until complete clean EOF there are **no file bytes, authored metadata, digest
manifest, attachment allocation or shared lookup on disk**. Only content-free
operation ownership/reservation/timeout bookkeeping may persist, like existing
lock bookkeeping. Chunk hashes and source metadata remain RAM-only then. After
clean EOF persist the checked receipt/manifest; only then create a private file.
Each pass-2 chunk is buffered fully, verified against its pass-1 SHA-256 and only
then written. Verify whole-file hash/length again before Ready. A changed local
file, MIME/name or byte causes `source_changed`, no Ready publication; CLI uses
one open regular-file descriptor for both passes, seeks to zero and compares
fstat identity/size/mtime plus hashes. Browser reuses the captured File object
and slices; identity is still proved by server hashes, not File timestamps.

| Secret-store event | Upload already begun | New send / compose binding |
| --- | --- | --- |
| Add, Replace or Delete during either pass/finalize | Finish only original snapshot's exact checked bytes, as existing one-command semantics permit. No new content fields may enter that admission. | Select one **fresh** current snapshot for all text/metadata and every referenced file; stream-scan all bytes before any message/bind effect. Newly matching values refuse the whole send; Ready files/draft remain for correction. |
| Store temporarily unavailable after a usable snapshot was selected | Pinned usable snapshot stays authoritative; no store reread needed to store/finalize the identical bytes. | Fresh snapshot failure returns closed 503; no send/bind. |
| Genuinely `key_locked` with no usable key at Begin/send | Preserve the current documented allow-without-matching gap; record availability in the private admission receipt. Never manufacture `key_locked` from a different error. | Same existing policy at that fresh admission. Do not claim split-secret protection in this state. |
| Retained usable key despite keyring lock | Continue matching normally. | Fresh snapshot uses retained usable key normally. |
| Restart loses pre-clean snapshot/carry/hashes | Mark checking operation failed (`operation_expired` receipt reason); nothing to spool/recover. | A later fresh upload/send needs a fresh snapshot. Prepared clean receipts can recover identity, not authorize new content or token use. |

Keeping a snapshot across chunk requests is one logical command, not a new
current-only exemption for messages. No accepted historical sent bytes are
rescanned just to download them; a new authored reference/copy is checked at its
own admission. A later match does not authorize deleting the existing file.

## Private staging, atomic bind and message status

Use `<org>/threads/.upload-staging/<operation_uuid>/` for checked bytes,
mode 0700 directories /0600 files. Validate every directory/file descriptor with
no-follow, regular-file, single-link and containment checks; opaque generated
filenames only. **Never** use default tempfile/TMPDIR, `/tmp`, tmpfs or a
cross-filesystem rename. Check staging and destination device identity and reject
memory-backed filesystems before the first write. The source File remains with
the client during pass 1. A New thread has a private draft/operation, **no thread,
message, inbox event, Shared Artifact or discoverable attachment** until send.

Proposed additive org-owned tables (new installer validates existing layouts;
no existing column is renamed/reinterpreted, no overloaded audit task_id):

| Table | Required persisted facts / constraints |
| --- | --- |
| `thread_file_operations_v1` | org-local UUID PK, actor/proof-origin IDs (never raw session/token), destination IDs, phase/CAS revision, lease/deadline, reserved size; after clean only: name/MIME, size, per-chunk hashes, whole hash, admission revision/availability, attachment ID, staging file identity, cleanup state, eventual send/thread/seq. Before clean contains control facts only. |
| `thread_file_usage_v1` | Reconciled physical usage epoch, per-operation reservation, materialized bytes, holds; uniqueness by operation; no second independent quota owner. |
| `thread_message_operations_v1` | unique `(actor_id,send_uuid)`, canonical request digest, destination/proof origin, state, original thread/seq/result and content-free failure; exact attachment-op list after successful content admission. A pre-admission in-progress row stores only routing/control IDs, not rejected authored text/digest. |
| `thread_file_bind_intents_v1` | send UUID, operation ID, generated source/destination, no-follow inode/device identity, size/hash, phase; durable before filesystem moves, settled by message transaction/recovery. |

Reuse `thread_scoped_attachments` and `thread_message_attachments` unchanged for
sent-file projection and historical readers. Add a side table for checksums and
operation linkage; legacy rows need no invented digest. New tables are optional
to old DB files until installed; read-only use of old databases does not mutate
them. Schema installation is explicit additive org initialization under existing
schema/access rules, not a lazy GET migration. A rollback reader ignores side
tables and sees standard thread attachment rows/paths. Old binary parsing may
read metadata but its old CLI/store cap and Blob readers cannot promise bounded
1 GB retrieval: the first shipping implementation is a **reader floor**. Deploy
the floor everywhere before ever enabling writers. Never roll below it with
accepted large files; neither size limits nor switches fence historical reads.

Extend existing JSON compose, compose-as-agent, reply and send bodies with an
optional closed `file_commit={version:1,send_id,operation_ids:[UUID...]}`. Keep
existing body/ref shapes otherwise; file operation refs plus legacy/shared refs
total ≤5, no duplicate op. Require file_commit for all upgraded-client sends,
including zero-file sends, to make their uncertainty safe. Old callers without
it keep existing behavior; do not claim retroactive idempotency for old clients.
New endpoint `POST /thread-message-operations/{send_id}/status` takes Control and
returns exactly `{version:1,send_id,state,thread_id:null|string,message_seq:null|integer,
error:null|Error}`, with states `not_started`, `checking`, `committing`,
`committed`, `failed`, `held`. UUID uniqueness is scoped to immutable actor/org.
Ownership mismatch is 404; no request body/recipient/name leakage.

Algorithm for send:

1. Authenticate current caller and exact destination; serialize the send ID and
   referenced file operations. Canonicalize/freeze submitted text, subject,
   explicit and body-derived recipients, legacy refs and file-op IDs. Same
   send ID + different payload/destination is 409 `operation_conflict`. Hold
   unsent files against cleanup while the command scans. Validate all files Ready,
   same draft/destination/owner; a pending upload cannot become an implicit send.
2. Under one new current secret snapshot, stream-scan all selected bytes,
   including shared legacy refs, plus authored text/metadata. Use immutable
   open descriptors and verify identity/hash. No DB writer lock across network
   upload or long scan. New secret refusal/failure leaves all Ready files intact;
   immutable submitted files cannot be replaced during the scan.
3. Revalidate participation, thread open status, recipients/current naming and
   invocation/task proof at effect boundary. Allocate the **real** thread ID for
   compose only now. Persist content-admitted bind intents; rename checked files
   to `<org>/threads/<real_id>/attachments/<attachment_id>`, fsync files and both
   directories. Names/IDs are unique; never overwrite another file. A move is
   still unavailable to ordinary list/GET until COMMIT.
4. One caller-owned SQLite transaction writes thread/message, standard private
   attachment rows, message refs, operation `bound`, send receipt `committed`,
   invocation consumption/settlement and existing durable arrival/delivery work.
   No per-file transaction can publish half a message. Existing shared generation
   binding stays in that same owner transaction. On COMMIT, transfer reservation
   to sent usage exactly once; outbox/events can replay from their original IDs,
   never create a second message. Reuse existing delivery recovery; do not invent
   a separate best-effort post-commit token queue.
5. Return the ordinary endpoint result plus `{send_id,message_seq}`. Receipt
   lookup returns that exact result identity if the response was lost. It checks
   ownership/participation before inspecting a consumed original invocation;
   only a committed matching receipt bypasses “pending invocation” for receipt
   replay, never for a new send. GET/status never send. Preserve idempotency
   tombstones while the message exists; no TTL may enable duplicate send IDs.

A confirmed pre-effect failure is terminal for that send ID. Explicit Retry,
including an unchanged draft, uses a new send ID while reusing the same Ready
file operations; replaying the old failed ID returns its failed receipt. A new
send ID is permitted only after status confirms the old attempt terminal.
A definite failure cannot later commit. Unknown/held or
in-progress receipts block any resend, including Enter and “checking status”.
If no operation row exists, a linearized `not_started` read under the same ID
lock confirms no send; the client may explicitly issue that original ID again,
not synthesize a second message ID. Lost **upload finalize** response uses upload
status and recovers the same Ready attachment; lost **send** response uses send
status and recovers the original message. These are different operations.
Compact terminal upload manifests once their digest/ownership is projected into
the sent side table or confirmed cleanup receipt, but keep the small operation
ID/owner/outcome tombstone. Never recycle an old operation ID into another file.
These control receipts carry no automatic sent-file expiry policy.

## Cancellation, crashes and bounded cleanup

Cleanup authority is narrow: positively owned, **never bound** staging from this
protocol. No age-based sweep of historical thread files, guest files, Shared
Artifacts, unknown directories or sent private files. State/phase changes and
cleanup/bind share the same operation lock and SQLite CAS revision. A send pins
Ready inputs before scanning; cancel cannot delete those descriptors or win
after bound COMMIT. A dropped client connection is uncertainty, not a cancel.

The cleanup predicate is conjunctive: operation terminal/expired, no active
writer or send pin, matching generated path and no-follow device/inode/single-link
identity, matching recorded extent/hash where complete, and **absence of every
standard message reference and committed send/bind receipt** under the same DB
writer interval. Rename destinations are included in the intent's ownership
proof. Recheck immediately before unlink. A missing/incomplete identity or
reference query, symlink, replacement inode, hard link, unknown journal or
uncertain COMMIT becomes `held`; retain/count bytes and report a content-free
operator diagnostic. Never guess absence from a missing process or lost reply.

Use the existing daemon lifetime lock and org access fence to prove exclusive
restart recovery. Runtime startup reconciles only these protocol journals, in
bounded batches (100 operations/tick, 10 seconds/tick); cursor and held usage
survive. Live expiry maintenance runs once/minute, under the same locks. It can
finish a previously authorized cleanup after a crash; it cannot delete a sent
file. If identity proof is unavailable, recovery stays held and future admission
may close rather than discount storage. No live restart or deletion is performed
by this design task.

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
| Send scan / before bind intent | No message. Restart makes the attempt confirmed failed only after excluding a committed receipt; files still Ready, no pending send pin. |
| Bind intent COMMIT / any subset of renames / before message COMMIT | Intent accounts for every source and destination. Exclusive recovery checks the message/receipt transaction first. If uncommitted, return matching files to Ready with same-filesystem reverse renames, or hold exact uncertainty; no automatic send. Staging expiry can then clean only under the predicate. |
| Message COMMIT / response lost | All file refs, bound ownership, message identity and receipt committed together. Recover/send status yields same thread/seq; **never compensate/delete**. Original durable delivery work continues, no duplicate invocation/message. |
| After committed cancel / response lost | Tombstone returns cancelled; no new allocation or unlink on replay. Retry starts fresh only after this proof. |
| Daemon restart with unknown old process/lock custody | No cleanup or new publication until normal exclusive recovery proof. An expired deadline or dead-looking PID alone grants none. |

“No orphan” in normal Cancel/Retry/drop tests means no unreferenced **unaccounted**
physical file after confirmed cleanup; adversarial replacement or missing proof
must deliberately retain a visible held object, never delete uncertain data.
Test both outcomes. No cross-session resume: refreshed clients may inspect/cancel
original custody, but new transfers restart at zero. Ready files can still bind
in their original live draft; persisting a browser File for resumed transfer is
not part of this proposal.

## Capacity and accounting

One org-owned usage service covers **all private thread files**, including old
founder/agent files and guest-created private files; guest quotas remain extra
unchanged gates. Shared/task files count only in their existing stores, not
private org usage. Count legacy files, Ready staging, materialized chunks,
rename intents, held/uncertain bytes once by proven identity, plus unmaterialized
reservation. Do not double-count a rename; replacement/unknown objects count
conservatively. Existing files are not migrated, expired or deleted to fit a
new number. Reconcile DB refs against a bounded no-follow filesystem inventory
(100,000 entries/60 seconds per inventory epoch, incremental cursor allowed).
Any incomplete, unsafe or changed inventory is `usage_unavailable`, not zero.
Read/list remains available under usage failure, subject to normal file identity.

Before Begin, atomically reserve the known whole length, or 1 GB for unknown
length, under org accounting and a **daemon-wide filesystem reservation lock**.
Per-org quota serialization alone is insufficient when three orgs share a disk.
Each admitted file needs only one full disk copy; pass 1 is RAM/hash only, pass 2
stages and rename does not duplicate. Add bounded journal/block overhead to the
filesystem reservation. As data materializes, subtract materialized allocation
from outstanding reservation before comparing current statvfs availability.
Require `available_bytes - outstanding_unmaterialized_reservations - new_reservation
>= configured_free_disk_floor`; equality permits admission. Account for block
rounding/inodes as well as logical byte quotas; query statvfs before each chunk
write and finalize. Other host writers can still fill the disk: ENOSPC is 507,
short writes/errors never Ready. Keep journals and held bytes counted when full.

Configuration is explicit org policy (proposed names, not installed settings):
`private_thread_storage={limit_bytes,warning_bytes,over_limit_policy}` and
filesystem `private_thread_free_disk_floor_bytes`. `limit_bytes`/floor must be
positive integers, `0<=warning_bytes<=limit_bytes`; policy is exactly
`refuse_all_new_files` or `refuse_files_over_10_mib`. Missing/invalid values leave
large admission off (`capacity_unconfigured`). Recommend a **10,000,000,000-byte
floor** as a starting operator/founder decision, not a provisioned guarantee;
reserve the floor once per filesystem, not once per org. Existing ≤10 MiB paths
keep pre-feature behavior until the approved policy is explicitly activated;
capacity code can ship dormant before that answer.

For a hard total, require `used+reserved+incoming<=limit`. For the recommended
small-file exception, apply that inequality to files >10 MiB; smaller ones may
cross it but still require floor/inode headroom. At/above the configured warning,
show an org storage warning on selection/status and content-free operator health;
do not call a warning a refusal. A confirmed quota refusal reports 413 with
used/reserved/requested/limit through a separate closed capacity detail
`{code,max_bytes,retryable,used_bytes,reserved_bytes,requested_bytes,limit_bytes}`;
no filenames or other org's usage. At exact total allow; +1 refuses for the
selected policy. Reserve all five before transfer only if all fit; otherwise
keep accepted Ready rows and show per-file refusal, never implicitly send fewer
files. Cancel/expiry releases only after proof bytes are absent; lowering a limit
does not evict existing files or revoke already-reserved uploads.

## Streaming reads and every existing reader

Upgrade private GET and add HEAD at the existing authenticated attachment URL;
do not create a second public download endpoint. Current founder/agent access,
participation, invocation purpose/status and source existence checks run before
headers on **every** new GET/HEAD/range. Include matching checks on bounded
segments of a long response (per 2 MiB or 5 seconds, whichever first) so revoked
access closes the stream; already delivered bytes cannot be recalled. A new
range cannot inherit authorization from the old range. Ordinary sent reads do
not rescan secrets or acquire upload admission.
New agent readers use the same bounded proof header; retain the existing query
proof form for old CLI compatibility, without adding proof to any new URL.
Founder readers retain their existing actor selection and bearer path.

Open a no-follow, regular immutable file descriptor after resolving its exact
authorized thread/attachment or shared generation. New files use stored SHA-256
as a strong `ETag` (`"sha256-<hex>"`); legacy small files can be hashed in bounded
blocks on the held descriptor, without rewriting historical metadata. Identity
includes device/inode/size/mtime_ns/ctime_ns, and digest at publication; detect
unexpected replacement before returning a new range. Do not call mtime alone a
strong ETag. No compression/content transformation; bytes and lengths are original.

| Request | Response contract |
| --- | --- |
| GET, no Range | 200, exact Content-Length, Content-Type, safe existing Content-Disposition, ETag, `Accept-Ranges: bytes`, `Cache-Control: private, no-store`, `X-Content-Type-Options: nosniff`. Yield ≤64 KiB blocks with awaited backpressure; close descriptor on disconnect. |
| One valid `bytes=start-end`, `start-`, or `-suffix` | 206, inclusive clamped end, exact `Content-Range: bytes start-end/size` and selected Content-Length. Seek descriptor directly, never read preceding content. Empty file has no satisfiable byte range. |
| Invalid, multiple, unsatisfiable or oversized Range syntax | 416, `Content-Range: bytes */size`, no file body. Bound header parsing to 256 bytes/64-bit checked integers. Suffix zero, negative values and start>=size refuse. Multiple ranges are unsupported, not concatenated. |
| If-Range matching strong ETag | Honor range. Weak validators or mismatched validators mean 200 full representation by HTTP semantics; bounded preview client must detect 200 and abort before consuming beyond its budget, not call `.blob()`. No Last-Modified/date If-Range promise in v1. |
| HEAD | Same auth/identity/representation headers as no-Range GET, no body; ignore Range per GET-only Range semantics. No reads that allocate a whole file. |
| Missing/replaced/held file or access loss | Existing non-leaking authentication/denial/lifecycle result or content-free 404/503; no “expired” inference, no alternate generation/source. After headers, terminate body on failure rather than appending JSON to file bytes. |

Use the same range/identity primitive behind **existing** shared authorized
delivery where the viewer needs it; preserve generation pins and lifecycle
checks. Legacy shared ≤10 MiB Download remains usable throughout rollout. A
bounded prefix fetch must cap actual consumed bytes at limit +1 even if metadata
lies or a server/proxy ignores Range. Never trust Content-Length alone.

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

The browser media element/download manager cannot attach the SPA bearer header.
An authenticated `fetch()` does not make a later `<video src>` or `<a href>`
authenticated. The current full Blob workaround is unsuitable for 1 GB.

| Option | Decision against actual auth/CSP/platforms |
| --- | --- |
| Same-origin service worker forwarding requests with bearer | Preferred for secure browser origins (HTTPS or trustworthy loopback). Keep authorization on every daemon request; use Response.body streaming, no cache/Blob. Requires same-origin worker asset, controller readiness and proof-custody tests. Does not work on ordinary HTTP LAN origins. |
| Cookie/session or short-lived URL ticket | Rejected for this implementation authority. Existing attachment routes are bearer-only; a cookie adds credential/CSRF/origin rules, a URL ticket substitutes a bearer capability and can escape/log. Short lifetime alone does not preserve access checks. Requires exact founder approval if selected. No public/long-lived URL. |
| MSE with authenticated fetch ranges | Does not solve full Download, and requires container parsing/segmentation, decoder support and eviction for tail-moov MP4, WebM, MP3 and PCM WAV. A whole media file is not generally a valid MSE segment stream. Excess complexity/new code for incomplete coverage; not the plain-HTTP fallback. |
| Fetch → user-selected writable file | Useful optional secure-context browser optimization where File System Access exists. Not a portable solution for Firefox/Safari or HTTP LAN; never silently substitute a full Blob fallback. |
| Native scheme resource / native Save dialog | Preferred in installed Linux/Mac app; reuses selected transport and native custody, not SW availability. Needs explicit document-bound registration since media lacks target/request-ID headers. No native drop from scope. |
| Full RAM, encrypted unchecked spool, external object store | Rejected: RAM violates bounds; unchecked encrypted spool still writes unchecked bytes; object store adds cost/auth/storage policy and also receives unchecked content. |

Standards checked 2026-12-04: [Service Workers](https://www.w3.org/TR/service-workers/),
[Secure Contexts](https://www.w3.org/TR/secure-contexts/Overview.html),
[Media Source Extensions](https://www.w3.org/TR/media-source-2/),
[File System Access](https://wicg.github.io/file-system-access/).
These establish API constraints, not support receipts for the installed browsers.

Proposed secure-browser worker contract: serve first-party JS at
`/attachment-stream-worker.js`, with **root SPA scope** so the actual thread page
is controlled; handle only `/attachment-stream/` resource requests and leave all
other requests unchanged. A narrow resource-path scope alone would not control
the thread page and cannot intercept its element requests. Explicitly allow
`worker-src 'self'` where browser CSP needs it, no CDN or remote worker.
An admitted same-origin controlled page
registers exact org/thread/attachment/generation, mode (inline/download), ETag,
owner client and connection generation via MessageChannel. The worker obtains
the existing bearer from that **live owning page**, in memory, for each request;
never persist it in CacheStorage/IndexedDB, never put it in the URL. Worker
restart needs a fresh owner handshake; no owner means closed failure. The
virtual resource address is a local dispatch key, not daemon authority: it must
also match the requesting controlled client's identity. A copied URL in another
tab/browser or direct HTTP access cannot fetch bytes. Daemon only sees the
original authenticated endpoint with existing source/participation checks.

For media the worker forwards Range/If-Range/HEAD, validates headers, pipes the
body with backpressure and aborts on page/target/access retirement. The element
uses the virtual same-origin resource; initial metadata reads total ≤8 MiB and
no autoplay. On Play use bounded readahead and stop owned fetches when paused or
closed. Seek to 90% must not fetch the preceding 90%; native element codec
support still needs actual fixtures. Track **explicit playing intent** separately
from buffering/seeking: two paused seeks cannot start playback; Pause invalidates
all older play/seek completions. Unknown duration never enables Seek.

For Download, an explicit click registers independent download custody and uses
a worker-backed download response with safe Content-Disposition and streaming
body; where available a user-selected File System Access writable is also valid.
Opening/closing preview does not cancel a handed-off download. Before handoff,
verify worker control/owner-client attribution; `FetchEvent.clientId` or equivalent
browser-proven initiator identity must establish ownership. **Do not authorize
a navigation/download solely from an unguessable local URL.** Some browser
download paths may not expose that initiator: this is an unverified feasibility
gate, not a claim of portable SW downloads. If it cannot be proved on a required
browser, that browser remains a release blocker requiring another approved
delivery design. Worker suspension/page exit may abort a transfer when no live
owner can supply authority; show truthful interrupted/unknown status, not Saved.
UI says Download started only after actual transport/manager handoff; completion
is reported only if the chosen writable/native transport observes it.

Plain HTTP LAN: inspect `isSecureContext` and worker/controller support before
selecting a large transport. Show the precise unavailable transport result and
retain drafts/Ready files; this is **not acceptable final full-scope support**.
No SW via insecure-origin browser flags, no bootstrap exposure or cookie fallback.
The manager must settle secure access or request founder approval for a specific
alternative before enabling the feature on the required browser topology.

## Linux GTK and macOS native shells

Two-MiB raw chunk requests avoid the current 64 MiB upload body cap in local
and remote mode. Keep the cap for general API bodies; avoid multipart encoding
and the whole-file JS adapter. Retain current selected-target admission,
read-only remote config classification, interruption, cancellation and “possible
send” uncertainty handling. Add only the exact new file-proof/idempotency headers
to native request allowlists; no passthrough of arbitrary identity headers.

For both shells, add a narrow existing-bridge method to register a read resource
from the admitted Main document: exact source IDs, expected target generation,
ETag, inline/download mode and opaque resource ID. Native stores the mapping in
that document's lifetime. Its scheme resource handler verifies originating Main
document/context and current selected target, generates its own request ID and
target header, and calls the **same** daemon GET/HEAD with native-injected bearer.
Do not exempt bare `/api/v1/...` media requests from mandatory target/request-ID
checks. Validate the native document binding at every new seek and retire it on
navigation/target switch; a resource ID alone in another document grants nothing.
No raw bearer or remote origin reaches a media URL. Existing CSP `media-src
'self' blob:` permits a same-origin native resource; do not loosen frame/object
or external-origin rules. Origin/initiator behavior of WKURLSchemeTask and GTK
URI requests must be demonstrated; lack of such proof blocks this transport.

Linux: change `app_scheme.py` allowlists (If-Range, identity Content-Length),
`app_scheme_webkit.py` resource dispatch/cancellation/bounded pipe, and
`client_runtime.py` remote body accounting. Mac: matching changes in
`HappyRanchApp/AppScheme.swift`, `AppSchemeScripts.swift` and
`HappyRanchSupervisor/AppAPITransport.swift` plus bridge DTO owner. Replace the
128 MiB **total** response refusal only for validated attachment responses with
the advertised exact size and ≤1 GB original-byte bound; retain existing caps
for ordinary responses. Historical accepted objects must remain readable even
when a future admission cap changes. Carry Content-Length, Content-Range,
Accept-Ranges and strong ETag faithfully; If-Range is not currently allowed.
An SSE exception is never an attachment workaround.

Response **streaming is not sufficient without backpressure**: GTK worker writes
into a bounded GIO pipe and blocks until consumption; Mac replaces unbounded
AsyncStream accumulation with a bounded byte queue and URLSession suspend/resume
or equivalent pull credit. Each active stream has ≤8 MiB application-owned
buffers end to end, including transport framing, task/event queues and scheme
handoff copies. One reader and one writer per transfer; downstream stop cancels
upstream promptly. Cap four native attachment responses, one active upload body;
queue or refuse extra streams without allocating file-sized storage.

Full Download uses the native Save dialog initiated by a user action. Open a
user-selected destination through the platform API, stream from the selected
local/remote transport to an owned `.part` sibling, hash/count, fsync and rename
after completion; never overwrite an existing destination without native consent.
On failure/cancel remove only that new partial file with its captured identity;
never delete/replace an uncertain user file. Disk-full is visible. Download
ownership survives viewer close but not an unauthorized target switch; no replay
onto the new target. Do not route 1 GB through JS/native base64 messages or assume
custom-scheme WKDownload/Gtk download-manager support. This destination contains
already-admitted read bytes and is unrelated to server pre-admission staging.

Venues: stdlib Linux scheme/client fixtures and native Swift tests can cover
framing, ownership and bounds; real Linux WebKitGTK 2.40+/WebKit2 4.1 display venue
(local disposable GTK/Broadway/X11/Wayland per
[Linux handbook](../operations/linux-release-handbook.md)) must cover actual
Save/seek/paused behavior. The existing Jenkins `happyranch-mac-native-probe`,
`SUITE=app-scheme`, exact SOURCE_SHA is the Mac venue; extend its reviewed suite,
not Jenkins configuration, under a later authorized task. See
[probe contract](../../ci/jenkins/mac-native-probe/README.md#mac-1-product-app-scheme-suite).
Remote mode needs actual pinned native remote transport, not only fake HTTP.
No GTK GUI, Mac probe, installed shell, codec or remote-path test ran in this
design task; a Linux-only source inspection cannot certify Mac behavior.

## CLI contract and compatibility

Keep `threads compose/reply/send --attach` as the ordinary-file journey. Add
`threads attachments upload` for a standalone private upload operation and
`threads attachments status`, `threads message-status` for explicit reconciliation;
`threads attachments get` streams fetch to its destination. Existing task
`attach-upload` and explicit `--shared` remain separate and capped at 10 MiB.
Probe capabilities before selecting the new protocol. New daemon + old CLI
continues old ≤10 MiB upload behavior; new CLI + old daemon uses the legacy path
only for ≤10 MiB and refuses larger locally with an upgrade explanation. Never
send two-pass chunks to an absent endpoint or fall back to Shared Artifacts.

New upload reads one regular file descriptor with 2 MiB chunks twice, fstat and
hashes as above; no read_bytes or combined list of file bytes. Fetch uses 64 KiB
HTTP chunks, owned `.part` sibling, count/hash and atomic completion; no
`r.content`. Set connect timeout 10 seconds, byte read/write inactivity 120
seconds, no short transfer-wide timeout; bound by the same 24-hour operation
deadline. SIGINT requests cancellation and checks status once; unconfirmed
cancellation exits uncertain with original operation ID, not a success claim.
Progress to stderr: Checking pass bytes, Storing pass bytes, Finalizing, Ready,
then Sending/Sent separately; JSON result/IDs go to stdout only. Never print
invocation/session/bearer proof. “100%” is transfer completion, not message Sent.

New subcommands' exit contract: 0 confirmed Ready/Saved/committed send; 2 local
usage/unsupported daemon/size validation; 3 confirmed server refusal (including
content/size/quota/permission); 4 confirmed transient failure with safe explicit
retry; 5 uncertain/held result (print IDs and Check status command); 130 confirmed
user cancellation. An uncertain Ctrl-C exits 5, not a misleading 130. Existing
legacy commands retain their old exit behavior unless they opt into the new
file_commit path; audit `_ok`/exception mapping before changing it. New CLI
large fetch is bounded; **old CLI fetching an accepted large file still buffers**,
so help/capability warnings must require the upgraded CLI for large downloads.

## Web state mapping and ownership

Use a shared upload queue/controller for reply and New thread. Exactly one
active file transfer per composer, not five parallel 1 GB buffers. Each row holds
client File, operation UUID, original org/native-target generation, composer
instance, draft ID and immutable destination. Async results compare **all** of
these before updating visible state. Closing/reopening creates a new UI instance
without erasing original-operation custody; a separate unresolved-operations row
keeps Check status available. Never clear/close a replacement draft from an old
callback. Locale changes only render copy; they do not restart uploads, playback,
requests or snapshots, and preserve focus/caret/selection.

| Design state | Protocol/UI meaning and permitted action |
| --- | --- |
| U01 | No selection; show exact decimal limit and five count, capability/capacity warning where relevant. |
| U02 | Client queued; no body being read; Cancel removes only this row or cancels its existing reservation. |
| U03 | Reliable byte progress across **both** passes, denominator 2×original length. Label pass and network bytes clearly; no fake “file sent” at first-pass 100%. Raw XHR upload progress where supported; otherwise server-confirmed chunk counters. |
| U04 | Unknown length/unmeasurable transport; indeterminate Uploading, no invented percentage. |
| U05 | Whole-file end-check / fsync / finalize; indeterminate Checking file. Transferred 100% still cannot send until ready Status. |
| U06 | Server Ready, original destination only; Remove cancels unsent staging, no auto-send. |
| U07 | Confirmed failed; Retry starts from zero with a new operation after original terminal result. Other Ready rows survive. |
| U08 | >1,000,000,000 local preflight or authoritative 413; clear exact maximum, no truncation. |
| U09 | Sixth selected/ref-count >5; preserve existing five. Count all private/shared refs together. |
| U10 | Confirmed org quota refusal, distinguish warning from refusal; no automatic policy change. |
| U11 | Free-disk floor/inode/ENOSPC; retry only after failed terminal status/capacity recovery. |
| U12t | Store/scanner temporarily unavailable; no Ready; explicit status then safe Retry. |
| U12r | Secret/content refusal; fixed localized copy, retain draft, remove/reselect corrected file; no automatic replay or secret detail. |
| U13 | Cancelling request, disable duplicate Cancel/Send; wait for operation outcome rather than assuming abort means deletion. |
| U14 | Confirmed cancelled/no owned staging; Retry new UUID at byte zero. |
| U15 | Cancel result uncertain; Check status on original UUID, no retry/new send. A bound result becomes acknowledged original send, never cancelled. |
| U16 | Upload/finalize result unknown; Check status only. Ready result restores original row/destination, failed result unlocks Retry, held/unknown stays unresolved. |
| U17 | Frozen message snapshot with send UUID; block Send **and Enter**, attachment mutations and destination changes throughout sending/status checking. |
| U18 | Confirmed precommit send failure; draft and identical Ready objects survive; explicit retry with new send ID, no re-upload. New send permitted only once old attempt is terminal. |
| U19 | Send outcome unknown/checking; no second Send/Enter or changed-recipient reuse; lookup original send UUID, not upload UUID. |
| U20 | Committed receipt with exact thread/seq; clear only submitted snapshot fields/rows in the matching composer instance. Never equate transfer percentage or timer with this state. |

Lock recipient edits while preparing (U03/U04/U05/U13), unresolved uploads
(U15/U16) or sending/unknown/checking send. Correct general copy:
**“Recipients are locked while files are being prepared or their status is
unresolved.” / “文件正在准备中或状态尚未确认，收件人已锁定。”**
Keep the specific prior-unknown-upload custody notice separately. Once outcomes
are resolved, an allowed recipient change releases the old Ready refs and asks
for reselection under a fresh destination; never transplant an uncertain upload.
Subject/body edits after preparation are allowed until Send freezes them;
body-derived recipient changes must be validated against the captured destination
and request reselection if the audience changes. An old snapshot result does not
erase later edits.

Phase 1 viewer rules remain: one viewer, exact initiating entry **occurrence**,
thread/list/nested reading scroll and draft/caret restoration; stable focused
Markdown-link occurrence through non-navigation status/locale redraws, title
fallback only if removed. Current auth/denial/lifecycle answers override stale
pending/temporary state and clear unauthorized metadata. Preview Retry and
Download have independent cancellation/status. Keep V01–V25 states and PRD
budgets: text ≤1,048,577 fetched bytes including sentinel, ≤200,000 code points /
10,000 lines; Markdown ≤262,144 bytes /10,000 nodes, highlight ≤262,144 bytes /
2,000 lines; raster ≤20,971,520 encoded bytes /40M pixels; SVG ≤1,048,576 bytes;
PDF ≤52,428,800 encoded bytes /16M rendered pixels/page /current +2 neighbors.
No safer-renderer promise is established by this transfer design. Safe preview
fallback always preserves independently authenticated original Download.

## Memory budgets and measurement

These are acceptance budgets, not measured production results. Implement strict
credit/backpressure before enabling admission; socket, ASGI, framework and native
queues count, not just the application's explicit chunk variable.

| Layer | Bound / measurement contract |
| --- | --- |
| Daemon new upload path | ≤8 MiB live bytes per active body including copies (2 MiB chunk, digest/scan windows, server ingress and write buffers); two active bodies =>≤16 MiB. Check manifest ≤477×32=15,264 raw hash bytes/file; budget ≤128 KiB with Python object overhead. Snapshot ≤128 values /131,072 value bytes; carry ≤65,535; budget ≤256 KiB/active scan plus manifest. Bound live control metadata/status rows, no file-sized lists. |
| Legacy daemon path alongside it | Existing five-file RAM parser can hold 50 MiB **before copies**; give all attachment multipart admissions one global slot and require total legacy-path allocation ≤128 MiB by eliminating redundant copies. Do not claim a 16 MiB daemon bound while legacy traffic is unbounded. Enforce overall extra attachment allocation ≤192 MiB (128 legacy +16 upload +32 streamed reads +16 bookkeeping/slack). If it cannot be measured, keep large admission off. |
| Daemon downloads/send scans | 64 KiB read chunks, ≤8 MiB per application-owned stream including network queues; cap four attachment streams daemon-wide (32 MiB); one serialized send scan/org, two daemon-wide, ≤1 MiB each within bookkeeping/slack. Shared/guest paths retain bounded small-file budgets. |
| Browser upload/download | ≤8 MiB application transfer buffers per active stream; captured File references/slices, not full JS bytes. One upload and one download plus one active preview; previews retain their separate stated budgets. No service-worker caches of file bodies. |
| Native | ≤8 MiB application-owned buffers per transfer including all copies; one upload/four read slots =>≤40 MiB transport memory, separately measured native/webview/decoder RSS. No unbounded AsyncStream/deque. |
| Preview/interaction | Reference 4-core/8 GB desktop; ≤256 MiB steady preview RSS increase, p95 app interaction ≤100ms, overlay ≤500ms, Cancel/Close response ≤500ms and owned work stopped ≤1s. After 30 normal +30 interrupted cycles, retained app memory within 20 MiB warmed baseline with no monotonic growth. Record media/OS allocations separately. |

QA samples Linux daemon RSS/PSS (`/proc/<pid>/status` and `smaps_rollup`) at
100ms, baseline idle and peak with 1 byte, 10 MiB, 100 MB and exact 1 GB; repeat
two independent clients, a legacy multipart client, stalled readers and concurrent
send scan. Record process tree, interpreter/build SHA, total/max buffered bytes
from content-free counters, network shaping and OS page-cache effects. Mac uses
native process/VM allocation instruments plus WKWebView child RSS; Linux measures
GTK/WebKit children too. Browser heap/ArrayBuffers and worker allocation plus
process memory are required: stable JS heap alone misses native Blob/decoder
buffers. Show transfer buffer plateau as file length grows; do not assert RSS
must equal the logical 8 MiB bound, since allocators/decoders have overhead.

Design scratch probe (not daemon/app acceptance):

```text
python3 <task-scratch>/admission_probe.py                         exit 0
real Snapshot.contains + SHA256, 1,000,000,000 generated bytes/pass ×2
477 chunks, max 2,097,152 bytes; raw manifest 15,264 bytes
24 split positions of one synthetic secret refused; changed chunk detected
file bytes written: 0; Linux ru_maxrss: 23,992 KiB; elapsed: 1.744s
whole SHA256: fd162e67e97e75b97ca814e23608afae53d3bf388b9f37924d574bd4a229e176
```

This probe exercises the existing matcher on synthetic data and digest arithmetic,
not HTTP framing, native backpressure, cancellation, source filesystem writes,
all 128-value worst-case scan CPU, or production RSS. The real done-test and
memory plateau remain NOT RUN. Do not convert a scratch feasibility result into
a product PASS.

## Sequenced delivery PRs

Scores use KB `task-score-guide` (2026-11-28): effort is expected **agent-hours
including review/QA/rework**, not elapsed human days; E4=0.5–1h, E5=1–2h,
E6=2–4h. Complexity sums breadth/invariant risk/ambiguity/coordination/novelty
(0–2 each, min 1). These are suggested per-PR estimates for manager task creation,
not additive program scores or authority to implement. New behavior needs
independent review and scoped QA; docs-only design needs independent review.
No maker approves, QA-certifies or merges its own work.

| PR / owner | Exact file areas / bounded result | Depends on | E / C | Docs / skills in that PR | Safe before capacity answer? |
| --- | --- | --- | --- | --- | --- |
| P0 design / dev_agent | This spec + `docs/specs/README.md`; architecture review settles contracts and flags browser gate | None | 4 /8 | This spec, index; no skill edit | Yes; docs only |
| P1 daemon reader floor / dev_agent | `runtime/infrastructure/thread_scoped_attachment_store.py` descriptor reader, `runtime/daemon/routes/threads.py` GET/HEAD, authorized shared GET in `routes/artifacts.py`; range helper in existing infrastructure attachment domain; separate guest constant in `thread_guest_files.py`; no new writers | P0 approved | 5 /6 | `docs/agent-guides/contracts/threads-and-naming.md`, `org-secrets.md` reader/send distinction; OpenAPI/route-classification mirrors where changed | Yes; read existing small files, large switch off |
| P2 Linux transport / dev_agent | `packaging/linux/desktop/{app_scheme.py,app_scheme_webkit.py,client_runtime.py}` bounded response credits, header allowlists, registered media and native Save; existing GTK/native test areas | P1 wire contract fixed | 6 /8 | `docs/operations/linux-release-handbook.md`; no installed skill changes | Yes; feature registration gated, ordinary routes preserved |
| P3 Mac transport / dev_agent | `app/mac/Sources/{HappyRanchApp/{AppScheme.swift,AppSchemeScripts.swift},HappyRanchSupervisor/AppAPITransport.swift}`, bridge DTO owner; app/native tests and `scripts/mac_native/suite_app_scheme.py` | P1 wire contract fixed | 6 /8 | `app/mac/README.md`, `ci/jenkins/mac-native-probe/README.md`; no live Jenkins config | Yes; gated; actual probe requires separate authorized venue |
| P4 upload custody / dev_agent | New `runtime/infrastructure/thread_file_operations.py` domain owner and `runtime/daemon/routes/thread_files.py`; explicit org schema installer + `OrgState` hookup, configuration model, `content_boundary.py` raw-chunk boundary, `org_secrets` iterator integration; additive op/usage tables; disabled entry | P0; P1 floor before any writer enablement | 6 /8 | New `docs/agent-guides/contracts/thread-file-uploads.md`, affected `org-secrets.md` admission text, OpenAPI/classification/API adapter; formal upload/cancel model + TLC evidence | Yes; policy has no default/activation; do not alter existing schema semantics |
| P5 send/bind/idempotency / dev_agent | `runtime/daemon/routes/threads.py`, `runtime/infrastructure/db/threads.py`, `db/attachments.py`, new send/bind side-table owner; `_admit_message` bounded scan, same-transaction binding/receipt and durable delivery reuse | P1 +P4 | 6 /8 | `docs/agent-guides/contracts/threads-and-naming.md`, `web-and-cli.md` send result/status, relevant OpenAPI/classification; formal bind/crash model + TLC evidence | Yes; no enabled large uploads |
| P6 CLI / dev_agent | `cli/client/client.py`, `cli/commands/threads.py`, CLI parser/help/docs; streaming upload/get and status, explicit shared compatibility | P4 +P5 | 5 /6 | `docs/manual/pages/04-reference/` thread command page, thread-file contract; canonical bundled `runtime/skills/bundled/thread/SKILL.md` only if its fetch/upload instructions change (never materialized `.agents/.claude/skills`) | Yes; capability-gated, server stays off |
| P7 secure browser transport / frontend_engineer | New `web/public/attachment-stream-worker.js` first-party worker with root control and narrowly matched resource requests; new `web/src/lib/attachmentTransport.ts` owner and API adapter; CSP/resource serving only where required, NativeBridge registration adapter; no cookie path | P1; native path needs P2/P3 | 6 /8 | `web/ARCHITECTURE.md` transport ownership; new focused browser delivery contract linked from web guide | Yes for source; browser custody/HTTP release gate unresolved |
| P8 upload queue + New thread/reply / frontend_engineer | `web/src/features/threads/ThreadsPage.tsx`, `web/src/shared/threads/NewThreadDialog.tsx`, new thread upload controller, `web/src/lib/api/threadFiles.ts`, en/zh-CN keys; U01–U20 and original-operation custody | P4 +P5; P7 transport interface fixed | 6 /7 | `docs/agent-guides/web-and-cli.md` composer behavior and frontend acceptance mapping | Yes; UI capability false until server enabled |
| P9 viewer/media/Download / frontend_engineer | `web/src/features/threads/AttachmentViewer.tsx`, `lib/api/artifacts.ts`, `lib/attachmentPreview.ts`, en/zh-CN viewer keys; no full media Blob, bounded Range, paused intent, focus/link/scroll retention | P1 +P7, P2/P3 for shells | 5 /7 | Browser delivery contract and supported-format help; no new codec promise from extension alone | Yes; preserve existing small Download |
| P10 policy activation source / dev_agent | Existing org config/settings admission plus private usage service/config validation; approved exact limit/warning/policy/floor; persisted usage epoch and health warning; new large-upload off switch remains default false | Founder capacity answer +P4/P5; no invented defaults | 5 /7 | `runtime-and-configuration.md`, private storage/operations contract and exact approved ruling; no expiry policy unless separately approved | **No** for settled values/activation; dormant config mechanics belong to P4 |
| P11 integration/docs/acceptance / dev_agent, frontend_engineer for web-owned changes | Only missed wiring in named preceding areas, API/schema parity, existing private fixture/native probe suites and ordinary daily Product E2E cases under existing policy; no new E2E trigger; reader-floor/rollback package | P2/P3/P5/P6/P8/P9/P10 + resolved browser gate | 6 /8 | Update this spec status, `docs/specs/README.md`, web/CLI/operations support matrix and affected canonical skills; evidence links | Source checks yes; enablement/done claim **no** until all gates pass |

Parallel work is limited to truly disjoint files: P2 and P3 can proceed together
after P1; P4's new domain/routes can proceed while they work, but its shared
schema/config/API snapshot edits have one integration owner. P7 and P6 can work
in their disjoint browser/CLI areas after contracts stabilize; their shared API
snapshot changes are serialized by the daemon owner. P8 and P9 overlap catalogs
and API/transport wiring, so serialize shared files (or assign separate catalog
namespaces and one integration owner); do not claim they are wholly disjoint.
P1 precedes P5 because both touch threads.py; P4's org-secrets doc edit follows
P1's, P5 web-guide edit precedes P8's. P9's focused contract update follows P7.
Every implementation PR updates its own behavior docs; this design alone does
not replace doc parity. No top-level dependency, auth relaxation, production
restart/deploy or live settings change is bundled into any source PR.

Tests must follow `test-authoring-evidence-gate`: identify behavior, reachable
regression, independent oracle and existing coverage for each added/changed
test; capture attributable fail/pass evidence where supported. Use documented
private real-code fixtures for protocol/storage, native Python/Swift venues and
browser acceptance. Retired Python units and Web Vitest stay retired; general
integration stays skipped absent a specific authorized disposable venue. Do not
run Product E2E ad hoc or add a trigger; scoped acceptance can drive the real
app in an authorized dev venue. Required checks remain Source Boundary Lint and
Web Lint (Node 24), local `scripts/local_ci.sh all`, normal hooks, independent
review/QA and manager merge. Risky lifecycle PRs include a bounded TLA+ model
under `docs/specs/formal/thread-files/`, TLC evidence in review, no new CI gate.

## Finite acceptance cases

All rows are **NOT RUN** for the proposed product. Levels: D=private real-domain
fixture, H=real HTTP against a disposable dev daemon, B=real browser, N=actual
native app, C=real CLI, M=bounded model/TLC. Existing static lanes prove source
properties only. New private fixtures/commands must first be documented by their
implementation PR; this table does not invent a currently callable test suite.
Use synthetic secret values only and content-free logs. Record exact build/head,
fixture length/hash, request/status, operation/send IDs, venue/browser/OS and
resource peaks. Rejected secret evidence includes **no content or secret detail**.

| ID / requirement | Precondition and action | Observable result / independent oracle | Level and venue |
| --- | --- | --- | --- |
| T01 A03/A04/A11 done-test | Configured capacity/floor; materialize and actually read exact 1,000,000,000-byte fixture; app attach → Ready → send → Download | One message, private thread row/path; source and downloaded SHA-256 equal; no Shared Artifact generation/row/file. Both composers and founder browser/GTK/Mac direct+remote plus ordinary agent/API paths. | B/N/C/H; authorized dev app, GTK and Mac probe |
| T02 A03 byte limits | 999,999,999, exact 1 GB, +1, 0,1 byte; honest, absent and false lengths; malformed/truncated chunk framing | First two accepted given access/capacity; +1 fixed 413 with exact max, no Ready/file publication. Zero valid empty text; empty media invalid preview, no underflow. Count actual bytes, not sparse-file stat only. | D/H/C; disposable daemon |
| T03 A04 counts/compatibility | Five files (including private +shared mix), sixth, duplicate names/op IDs; existing shared/task/guest upload paths | Five retained; sixth/duplicate op refused; duplicate names independent. Shared/task/guest keep 10 MiB and guest aggregate/cache limits. | D/H/B/C; private fixtures +dev app |
| T04 A07 secret boundary | Available snapshot; synthetic secret at every offset spanning network/256 KiB matcher boundaries, one-byte/UTF-8/multiline secrets; all MIME | 409 fixed content refusal; before/after filesystem/DB business snapshot unchanged, no file/spool/attachment allocation; control reservation eventually released, no refusal content/audit. Existing matcher independent oracle. | D/H; real matcher +file-write observation |
| T05 A07 snapshot race | Add/Replace/Delete during check, store, finalize and before send; unavailable vs truly locked vs retained usable key | Original-upload snapshot semantics exactly as table; fresh send rescans and refuses new matches before bind; unavailable new admission 503; documented locked gap honest; old sent download unaffected. | D/H; isolated synthetic secret store |
| T06 protocol identity | Reorder/gap/parallel chunks; exact and divergent duplicate, duplicate checked/finalize, source modification between passes | No append on exact replay; exact same Ready attachment on finalize replay; divergent/reordered data refused, no unchecked write or retarget. Whole length/hash catches change. | D/H/C; fault proxy +source descriptor |
| T07 A05 slow link | 10 Mbit/s, 100ms RTT, transfer >30s; then 120s no actual bytes or 24h virtual deadline | Both passes complete without short whole-transfer timeout; inactivity/absolute deadlines expire as specified; status polls do not renew; progress names passes. | H/B/C; dev fault/shaping venue +controlled clock D |
| T08 A06 queued/inflight Cancel | Cancel before check, midcheck, midstore, finalize and Ready; Retry after confirmed result | No second message/attachment; exact owned staging removed or honest held; other Ready files/draft survive; Retry fresh ID, zero bytes. Directory and journal census proves no unaccounted orphan. | D/H/B/N; fault injection +real app |
| T09 A05/A06 unknown result | Drop after checked/finalize/message COMMIT before response; Check status during each stage | Same attachment/message IDs recovered; U16/U19 blocks Send/Enter while checking; no automatic resend, no duplicate DB message. Delayed original request also cannot create a second message. | H/B/C/N; disposable proxy and exact DB oracle |
| T10 crash windows | Crash at **each row** in crash table; cold start with/without proven exclusive lock | Recovery follows table, at most one bound message; committed files never deleted; known unsent staging compensated, unproven inode held/accounted. No chunk resume after restart. | D/H/M; disposable process, no live host daemon |
| T11 deletion safety | Replace/symlink/hardlink staging, add message ref concurrently with cancel, remove proof/receipt | Cleanup refuses uncertain object; sent/replaced file byte hash untouched; held usage visible. Model explores bind/cancel/recovery interleavings. | D/M; no-follow fixtures +TLC |
| T12 capacity | Unconfigured/off switches, at/exact/+1 limit, warnings, small-file exception/hard policy, two orgs reserve same filesystem concurrently; old private/guest bytes | Large off until configured; exactly one safe allocation when capacity only fits one; warning/refusal correct, legacy counts once, no cross-org double spend; small exception not called hard cap. Accepted reads remain available. | D/H; two-org fixtures |
| T13 disk/inventory failure | Floor exact/+1, inode exhausted, ENOSPC/short write/fsync/COMMIT errors, >100k/incomplete/unsafe inventory | Refuse/hold with truthful capacity result, no Ready partial, reservations never discounted on uncertainty; reads continue where identity valid. | D/H; disposable filesystem/fault venue |
| T14 A10 ranges | Full, prefix/middle/suffix/open-end, last byte, invalid/multiple/out-of-bounds/huge header, empty; HEAD | Exact 200/206/416 headers and byte comparisons to source slices; HEAD body empty. Seek uses offset, not discarded preceding bytes. | D/H/C; streaming client with read counters |
| T15 A10/A12 identity | If-Range exact/mismatch/weak; unexpected source replacement; malicious 200 to bounded Range | Correct 206 or standard 200; client consumes only budget +1 before abort on 200; no stale source splice, no full Blob. | H/B/N; fault server +network/memory capture |
| T16 A12 access | Missing bearer, wrong org/thread/op/actor, nonparticipant, missing/expired/consumed/wrong-purpose invocation; revoke between reads | Denial without unauthorized metadata/content; receipt exception returns only exact owned old result; cannot new-upload/send/fetch with consumed proof. Each new range and long-stream checkpoint rechecks. | D/H/C/N; synthetic principals |
| T17 A06/R1/R2 custody | Close/reopen draft while upload/send unknown; actual recipient edit, org/thread/native target switch, late callbacks | Original custody retained; no changed-audience reuse; no callback clears/closes replacement draft; corrected recipient-lock copy during active and unresolved work in both locales. | B/N; connected real composers |
| T18 R1/U17–U20 | Press Send/Enter repeatedly during sending/unknown/status checking; confirmed send failure then explicit retry | One message; immutable snapshot; Ready object IDs reused without reupload after failure; 100% transfer never Sent. Terminal original proof required before corrected new send ID. | B/H/N; request counts +DB messages |
| T19 A10 done-test media | Large qualified MP4 fast-start/tail-moov, VP8/Opus WebM, MP3 CBR/VBR, PCM WAV; Play, 10/50/90% seeks; two rapid seeks paused | Actual media plays/seek, no preceding 90% or full 1 GB download; ≤8 MiB initial metadata; paused seeks and late callbacks remain paused; unsupported tracks truthful. Measure per claimed browser/shell. | B/N; Chrome/Firefox/Safari +GTK +Mac local/remote |
| T20 A11 original Download | 1 GB, Unicode/quotes filename, unsupported/unsafe/preview-error source, user cancel/disk-full, viewer close | Exact saved checksum/count; stream to chosen destination, visible failure; viewer close preserves handed-off download; no deletion of prior/uncertain user file. | B/N/C; real destinations/native dialogs |
| T21 A12 browser custody gate | Secure origin SW restart, page/tab/target retirement, copy virtual URL to another client, download navigation lacks initiator; plain HTTP LAN | No request without live matching owner +bearer; no URL authority/cache. Missing initiator/SW refuses and records release gap; plain HTTP does not quietly fall back or claim support. | B/H; exact current browser versions |
| T22 native transport gate | Direct/remote GTK and Mac; >128 MiB streamed response, slow WebKit consumer, native media requests without API headers, target change | Chunk upload within cap; bounded response queue, native registered document supplies IDs safely; stop propagates, no replay onto new target, real Save/seek works. | N; local disposable GTK +existing Jenkins Mac app-scheme probe |
| T23 A14/A17 old sources | Private historical IDs; shared names pinned/unpinned/missing metadata; shared expired/deleted/replaced/pending states; disable writer/preview | Same historical source/lifecycle, no migration/renewal/substitution; old shared attachments open. Accepted large private Download works with switch off and reader-floor rollback. | H/B/N/C; seeded legacy DB +reader-floor build |
| T24 CLI | New/old client-daemon pairs, short/long source, source mutates, SIGINT with confirmed/unknown cancel, fetch failure | Bounded chunked upload/fetch, progress/stdout contract, declared exits; >10 MiB old-daemon refusal no shared fallback; new daemon accepts legacy small path. | C/H; actual CLI processes |
| T25 A15 memory done-test | 1/10MiB/100MB/1GB, two upload clients +legacy multipart +four slow downloads +send scan | Logical byte budgets enforced, RSS/PSS plateau documented; no 1 GB allocation; admission slots refuse excess before body buffering. Counter and OS measurements agree within explained allocator overhead. | H/B/N; profiler/shaping dev venue |
| T26 A08/A09/A13 previews | Existing PRD byte/line/node/pixel budgets at −1/exact/+1, hostile Markdown/HTML/SVG/PDF and codec negatives | Bounded fetch/decode and safe fallback; no active/external content; original Download unaffected. No new preview class. | B/N; Phase 1 fixture matrix +network capture |
| T27 A01/A16/R3 | Both entry points/repeated occurrences, focused Markdown link, async/error/locale redraw, nonzero nested scroll; Close/Esc | Exact focus/reading/thread position and draft/caret retained; no stale title fallback when link remains; modal trap incl Shift+Tab, inert background. | B/N; 1440×900 and 390×844 EN/zh-CN light/dark 200% +screen reader |
| T28 A15/A16 | 30 play/seek/open/close plus 30 interrupted cycles, reduced motion, locale changes while uploading/playing | Cleanup within timing/memory bounds; no live owned worker/URL/handle/request after close except explicit Download custody; no locale-triggered mutation or replay. | B/N; process/heap/handle profiler +requests |

## Review handoff and remaining evidence

This PR changes only documentation. Review the two-pass original-snapshot
boundary, receipt-only consumed-proof handling, crash ownership predicate,
small-file exception versus hard total, reader-floor rollback and unresolved
browser initiator/HTTP constraints most closely. Architecture review must precede
dependent implementation. Capacity values, browser delivery feasibility across
all required contexts and installed/native behavior are not silently settled by
merging this design.

NOT VERIFIED: actual 1 GB HTTP/file upload or Download, concurrent daemon RSS,
all-secret worst-case CPU/latency, filesystem crash/ENOSPC recovery, schema
upgrade/rollback, secure-browser SW download initiator attribution, native media
initiator/credit behavior, actual GTK/Mac/remote, codecs, screen readers and any
deployment/backup. The scratch matcher probe and current-source inventory are
the only feasibility observations; none of T01–T28 is a product PASS.
