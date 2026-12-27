# Memory Settings connection and consent

THR-438 #123–125. Each installed org starts off with no selected agents,
including upgrades with existing credentials. The server can index new notes after confirmation
and earlier notes after a separate review. The UI and task lookup are separate
work. No briefs are sent. Keywords, prompts, telemetry and launch stay unchanged.

## Before sending

Show the owner the exact destination, model and region. Explain that **Test
connection sends “The orchard opens at dawn.” to that service and may incur a
charge**, even if the test times out or the owner cancels after sending. The
provider also receives its dedicated key in the Bearer header. No note, task
brief or org identity is included. Only use a service the owner trusts with that
key. TLS verifies endpoint identity. Review the provider’s data handling separately.

## Request

Use one explicit `POST /api/v1/orgs/{slug}/settings/memory/test` with the existing
founder bearer and an available org. The current shared OS account and daemon
bearer do not distinguish people. Roles and session IDs grant no authority.

All browser operations below have the same local owner and org requirements.
The Python gateway has no allowlist entry for them. On macOS, `HomeConnector`
uses `SurfaceAllowList` to reject them with HTTP 403 before reading the daemon credential or
forwarding a request, even for a paired device. Remote Settings reads remain
available.

Submit a UTF-8 JSON object of at most 16 KiB. Supply `provider`, `model` and a
fresh dedicated `api_key` of 1–4096 visible ASCII characters without spaces.
Only Qwen takes `region`. Only Custom takes `base_url`. Duplicate or additional
fields, including sample overrides and activation requests, are refused.

| Provider | Model | Region | HTTPS base | Width |
| --- | --- | --- | --- | --- |
| `openai` | `text-embedding-3-small` | — | `api.openai.com/v1` | 1536 |
| `openai` | `text-embedding-3-large` | — | `api.openai.com/v1` | 3072 |
| `qwen` | `text-embedding-v4` | `beijing` | `dashscope.aliyuncs.com/compatible-mode/v1` | 1024 |
| `qwen` | `text-embedding-v4` | `singapore` | `dashscope-intl.aliyuncs.com/compatible-mode/v1` | 1024 |
| `qwen` | `text-embedding-v4` | `hong-kong` | `cn-hongkong.dashscope.aliyuncs.com/compatible-mode/v1` | 1024 |
| `custom` | Owner's model ID | — | Owner's full HTTPS base, including any path prefix | 1–8192 |

See the [OpenAI API](https://developers.openai.com/api/reference/resources/embeddings/methods/create/),
[default dimensions](https://developers.openai.com/api/docs/guides/embeddings/),
[Model Studio API](https://www.alibabacloud.com/help/en/model-studio/text-embedding-synchronous-api)
and [regional gateways](https://www.alibabacloud.com/help/en/model-studio/base-url).
Use a matching regional credential. For workspace-specific gateways, supply
the exact compatible base as Custom. There is no automatic substitution.

Custom accepts a public DNS name or public IP with an optional port and
unescaped path segments containing ASCII letters, digits, dot, underscore,
tilde or hyphen. Include `https://` and omit the final `/embeddings`. The base
is limited to 2048 characters. Userinfo, dot segments, query strings and
fragments are refused. Model IDs use 1–256 ASCII letters, digits or
`._:/@+-`. Check carefully before submitting a different host or path.
Never prefill, cache, log, redirect or automatically replay a request with a
key. Clear the key on destination changes, including port, region and base
path. Every Test requires the key in its body. A changed selection cannot use
the currently saved key, even for Test. The server cannot observe typing or
distinguish manual resubmission of an unsaved value.

## Exchange and outcome

Screen the destination, model, key and fixed text against current org secrets
before resolving the host. A locked unreadable snapshot or unavailable check
stops the test. A usable retained key still screens. Reject private or mixed
DNS answers. Connect once to one vetted numeric address, check the peer and
verify TLS against the chosen hostname with the packaged CA bundle. Ignore
environment proxies, credentials and CA overrides. No redirects or retries.

Append `/embeddings` to the base path, allowing one trailing slash. The POST
contains exactly `model`, the fixed string as `input` and `encoding_format` set
to `float`. The five-second request budget covers body reading, screening,
resolution, connection and response. A native resolver or store read may
finish after cancellation but cannot then initiate a send. The HTTP response
limit is 256 KiB including framing. Require HTTP 200, the selected model and
one data item with integer index zero and a finite numeric vector of the
expected width with finite nonzero norm.

For a reviewable Test, include the `revision` string from status in the
top-level JSON object. Both desktop transports carry this field. Direct
clients can still use the optional `X-Memory-Revision` header instead.
Do not supply both. A stale revision returns 409 without sending anything
or displacing a current proof. Success returns the
observed width and a random `proof`. The browser API fails closed if the
requested proof is missing and never retries Test. Omit the revision for
the original dimensions-only result, for example `{"dimensions": 1024}`.
That result cannot be confirmed. Test never saves a credential, vector or opt-in.
Responses use `Cache-Control: no-store`. On failure read `detail.code`.

| Code | Action |
| --- | --- |
| `unauthorized`, `not_found`, `org_unavailable`, `request_refused` | Check local owner access and the active organization. |
| `invalid_request`, `request_too_large`, `unsafe_destination` | Correct the fields, use a separate key and check the public HTTPS address. |
| `org_secret_content_refused`, `screening_unavailable` | Remove sensitive values or restore access to screening before testing again. |
| `invalid_key`, `quota` | Check the key and region, or review the provider's usage limits. |
| `incompatible_service` | Verify the embeddings path, model and response format. Chat support alone is insufficient. |
| `tls_error`, `connection_failed`, `service_unavailable`, `timeout`, `disconnected` | Check certificate trust, connectivity and service health before another explicit attempt. |
| `fresh_key_required` | Clear the key and enter a distinct key for the new selection. |
| `stale_review`, `stale_revision` | Reload status. Review the current settings and explicitly Test again for a new confirmation. |
| `invalid_selection`, `unknown_agent` | Refresh identities and choose active permanent IDs. Use remove for revocation. |
| `storage_unavailable`, `check_status` | Check local storage and unlock the OS key service. Read status before another action. Disable can revoke while the key service is locked. |
| `history_limit`, `history_unavailable`, `storage_limit` | Check workspace accessibility, migration state and size. Follow the recovery steps below before retrying. |

## Owner API

Paths are relative to `/api/v1/orgs/{slug}/settings/memory`. No query strings.
POST bodies are closed JSON objects up to 16 KiB. Unknown fields, duplicates,
client declarations of success, empty lists and repeated agents are refused.

| Operation | Input and effect |
| --- | --- |
| GET `/status` | Returns `revision`, `enabled`, `agents` (permanent IDs), `connection` and `issue`. The connection contains provider, model, region or Custom base where applicable, observed dimensions and a version number. No key or proof. |
| POST `/test` | The explicit exchange above. The only provider call in setup. |
| POST `/confirm` | Send `revision`, `proof`, observed `dimensions`, the unchanged provider input as `selection` (omit the Test-only revision inside it) and the full explicit `agents` list. Rechecks locally, saves the credential and replaces the selected set. Also used for rotation and switching. |
| POST `/change` | Send `revision` and a strict superset of current IDs as `agents`. Additions keep the current connection and all continuing grants. |
| POST `/remove` | Send `revision` and one enrolled permanent ID as `agent`. Revoke its grant. Last removal disables. |
| POST `/disable` | Send `revision`. Discard all grants and the saved credential. A fresh disabled record invalidates stale revisions. |

Setup writes return the same safe status. When `issue` is `storage_unavailable`, the
empty projection means access failed. Restoring access can reveal the previous
connection. Never assume it was deleted. A missing setup starts off. A damaged
or unreadable snapshot never provides active authority.

Before confirmation show the exact destination, potential charges and selected
agents. Explain that confirmation shares new active private note titles and text.
Later task lookup would also require a usable index. Exclude
history, directives, shared KB, transcripts, attachments, private proposals and
items failing screening. Earlier notes require separate per-agent consent.
Cancel by discarding the draft and proof without submitting a write. Aborting a
Test cannot recall a sample already sent. Neither disable nor removal can recall
previous transfers. Original notes and keyword search remain available.

## Authority and recovery

Each loaded org keeps one volatile review. A newer Test at the current revision
supersedes the old attempt even if selection validation fails. Order attempts
at entry. Before sending, accepting a response or confirming, let newer slow
bodies declare their revision. Only a current or unversioned Test claims
the slot. An earlier slow body cannot displace a later current attempt.
A successful review
expires after 300 seconds. The server checks a private keyed binding of the
random proof, current revision, exact typed input including credential, and
observed width. The revision binds the complete encrypted snapshot to that
loaded org. Detach or restart drops the binding. After resolution and TLS,
the server rechecks the latest Test, the saved snapshot and access to the
active key before the first authenticated write. A superseding attempt or
committed change wins against a pending send. A change after send discards
the late result without undoing the charge. No provider request occurs during save. After any successful
write all old tabs must refresh. A numeric connection version is a label only.

Memory uses a separate OS service and account based on the canonical installed
org root. It uses the same explicit Linux and macOS backends as the
[OS storage contract](../agent-guides/org-secrets.md), with no plaintext
fallback or retained Memory decryption key. `secrets/memory-v1.bin` is separate
from Org Secrets records, discovery and session injection. Portability already
excludes that directory. One AES-GCM record binds the credential, configuration
and grants to the account. Reads are bounded to 256 KiB. A stable no-follow
writer lock, byte comparison, private temporary file, fsync and atomic replace
publish one revision. A worker reads and parses candidate definitions without
holding the canonical roster lock or the team and note writer gates. This lets
task submissions and resolving replies read the roster even if a consent read
stalls. Require a regular file, match the opened file to its path and parse
its UTF-8 text against the permanent ID. These reads are speculative. Scan new
grants, sync the temporary file and dispatch the final worker outside the gates. Once
that worker is ready, allow up to one second within the five-second request
deadline to acquire both gates, check membership and recheck definition
and inventory metadata. The worker checks the earlier of the request,
gate and proof deadlines before starting the rename.

While queued or validating, cancellation or a detected disconnect can still
veto the rename. Release shared gates on abort and keep exclusive consent
and file ownership until the worker drains and the temporary is removed.
A native read can outlast the deadline. If the worker has already claimed
the rename, hold the writer gates until its outcome is known. No synchronous
file operation runs on the event loop. Directory sync runs outside both
gates. Successful replace commits the new record and invalidates all proofs.
Failure before replace leaves the prior record intact.
An unused OS wrapping key can remain after a failed first save. A timeout
after replace or a directory sync failure returns `check_status`. After
this error or any lost response, reload status before acting again. Do not
assume rollback or automatically repeat the operation.

There are at most 256 agents per selection. Each new grant captures a random
ID and the highest published MEM or LRN number among `.md` filenames in
the active `memory/` directory. All entries count toward the shared 100,000
visit budget, including temporary files and backups. Only published names
advance the cutoff. The scan records directory absence, identity and change
metadata plus the regenerated index identity. It checks them again after
the scan and under the roster and note writer gates before publication.
This catches a first GET moving legacy notes across the scan and additions
during sync. A changed inventory or exhausted budget refuses the entire save.

If `learnings/` exists, a new grant returns `history_unavailable` (409).
A legacy file can migrate under a different ID. When both directories exist,
normal migration skips the destination, even after an interrupted copy. For
legacy-only storage, open the agent's notes to complete normal migration and
check the result. If both trees remain, preserve both and request workspace
repair before retrying. Never treat an uncertain history as empty. Refresh
status and explicitly retry with a valid proof. Existing grants can still be
removed or disabled.

Setup never migrates notes, scans audit or uses note dates for eligibility. Edits, equal ticks
and missing dates cannot move the boundary. The indexer separately proves actual new creation beyond
this cutoff, current ownership and revision.
Imported or ambiguous notes do not acquire authorization from their numbers.
Renames keep permanent IDs. New agents never join automatically. A changed
provider, region, exact URL, model, width or key renews every selected grant.
Rejoining after removal or disable starts with a fresh grant even with the same
connection. No DB lock spans provider or OS service calls.

See the [bounded lifecycle model and TLC controls](formal/memory-consent/README.md).

## Per-agent index

Each operation below is POST under the same local owner prefix. Supply the
current setup `revision` and one selected permanent ID as `agent`. Review the
returned `connection`, `eligible`, `skipped` and `charge_warning` before starting.
Warn that the service receives the title and text of each eligible note and
may charge even for a failed request. Stopping cannot recall a prior send.

| Operation | Additional inputs and result |
| --- | --- |
| `preview` | Optional `mode` defaults to `history`. Lists counts for earlier or unfinished work. `reindex` selects only previously successful, still eligible versions, including missing or damaged vectors. Zero eligible means no proof. |
| `cancel` | Discard the outstanding preview for that agent. No transfer. |
| `start` | Repeat the mode and supply the preview's `proof` after explicit confirmation. A new preview supersedes the prior one. A proof lasts five minutes and covers the exact eligible versions on this attachment and grant. Changed selection, reused or expired proof gives `stale_preview`. Review again. |
| `progress` | Read current usable, failed, pending, unfinished and stale counts, stopped state and issue. Only completed current entries are usable. |
| `stop` | Mark pending entries unfinished. Reject late results and retain successes and failures. Stopping a batch leaves the grant for new notes active. |
| `retry` | Supply the observed `retry_proof` as `proof`. Only this exact set of current failures can be queued. A changed set or second click returns current progress without a new send. Review remaining unfinished work separately. |

Responses include the progress fields, `agent` and the safe connection.
Only preview returns nonzero eligibility and skip counts or a start proof.
Skipped counts cover excluded or unreadable candidate files in the scan.
Reindex only scans tracked IDs. A valid prior success stays usable until its
replacement commits. The same note can therefore count once as usable and
once as pending, failed or unfinished replacement work. A failed replacement
requires its current retry proof. After Stop or interruption, review that
replacement again in reindex mode. Neither path enrolls more history.
A damaged vector carries no usable credit. No response contains titles,
bodies or vectors.

### Eligibility and ordering

A successful authenticated entries POST, including the hidden legacy alias,
must have observed a grant before the serialized note write. After the original
write and audit, require the same grant, a new canonical MEM number above
the cutoff, and the actual raw revision matching the written record.
A PUT must continue an already tracked file instance or an overlapping
authorized creation. While the note writer still owns serialization,
each successful audit links the prior and resulting file stamps under
one grant. The next audited PUT must start at the preceding write's
resulting stamp. Only the latest matching receipt can admit work.

A queued or sent predecessor can become obsolete after audit but before
admission, including during final ledger staging. On normal retirement
it leaves its exact file stamp and attempt token on the live write chain
for that agent, grant and note. Progress can discard the obsolete row
before or after retirement. Only reconciliation can preserve the row's
enrollment evidence across row deletion. A valid ledger can be empty.
If the writer finds the ledger missing, discard that grant's reconciled
evidence before creating a fresh ledger. New creations and explicitly
reviewed history can still start one. A pending predecessor must still
be active or match that exact retirement. Neither path transfers old credit.
The successor must pass fresh screening and gets its own attempt.

Only the current transfer and the remaining queue count as active in
a running batch. A finished attempt leaves that set before the next
transfer begins. An unfinished, interrupted or timed-out pending attempt
cannot supply retirement evidence, even if later notes are still running.
Local deadlines and HTTP 408 or 504 responses end eligibility as soon
as the timeout is known, before waiting for screening. A PUT already
queued ahead of settlement cannot use that token. Progress still lets
the original transfer settle and the batch continue. Settlement
or cancellation of the admission, Stop, invalidation, grant loss and
restart end the volatile proof. It cannot bridge an untracked rewrite,
even with identical text.

A matching number, timestamp, slug or edit alone cannot establish consent.
Titles and bodies
are sent as the parsed title, one newline and the parsed body, preserving
its final newline. There is no task context, metadata, transcript, attachment,
proposal or KB lookup. Require unambiguous regular files, private agent
scope, recorded valid lifecycle, experiential or reflective provenance and
no promotion or inheritance. Legacy unknowns stay on keywords.

Open the Memory key and screen notes outside the review and index locks.
A status probe or first secret creation may stall the Org Secrets mutex.
Neither a pending transfer nor a progress poll waiting on it owns the
writer needed for revocation. One gate serializes local screening to avoid
competing for the store's exclusive read lease. At most four speculative
reads per attachment occupy native workers, including cancelled and
timed-out reads until they actually exit. The creation witness has half a
second. Key opens and single-note screens each have one second, subject
to the enclosing deadline. Full scans share the five-second route budget.

The index writer serializes ledger changes, Stop and consent publication.
Under this writer compare the sealed snapshot again, reload the ledger,
verify the scanned IDs for tracked-set controls and recheck the attachment,
roster and inventory. A control must still match the exact owner revision.
Check attempt and pending state for each transfer. A changed snapshot
permits one local reopen for the same grant. Stop fences pending work
before refreshing progress. Disable needs no usable key. A late lookup
cannot purge a restored grant or write a speculative ledger back.

Each transfer checks the original attachment, roster, definition,
credential, grant, current raw bytes, file identity and fresh content screening
before the authenticated write and again at publication. The transport uses
the tested width even for Custom. A changed directory can cause one fresh
local observation. A provider call is never replayed by this check.
Prepare the request after TLS and stage the encrypted vector and ledger
before committing a result. At each boundary take a nonblocking shared
lock on the existing Org Secrets writer inode and check the screened
inventory again. A prior secret replacement invalidates that observation.
A later writer waits through the authenticated handoff or the ledger
rename. Unknown screening or contention fails closed. The transport gets
one complete request synchronously after the loop releases the team and
note gates. No other loop writer runs in that interval.

Final checks have a 250 ms budget. Provider waits, OS service access,
scans and file syncs run outside both team and note gates. Once a rename
starts, the writer retains ownership through its native completion even
on cancellation. The provider deadline remains five seconds. Progress
rechecks access, sensitivity, revision and vector integrity. Retirement,
deletion and external changes also fail these checks.

### Limits and recovery

At most 64 live batches and four simultaneous exchanges per loaded org.
Each batch runs sequentially. An agent can track 1,024 records. A scan
visits at most 100,000 entries, reads up to 1,024 candidates and 16 MiB,
and skips individual files above 64 KiB or inputs above 8,192 UTF-8 bytes.
The ledger has a 512 KiB plaintext cap. Vectors contain at most 8,192
doubles each. No DB history scan is needed. Index failure leaves original
writes, search and audit intact. Review missed work explicitly once capacity
or service returns.

Private `secrets/memory-index-*` files use the existing Memory cipher with
separate authenticated bindings for the installation, org, agent, random
grant, versioned connection and file. Each ledger entry binds a fresh attempt
to its exact revision and file stamp. No note text or credential is stored
in this index. Use `status` after an uncertain save. Disable, removal or a
switch invalidates grants before file cleanup. Cleanup runs again on cold
attachment or first access. Files are unlinked without a secure-erasure claim.
On startup the router schedules cleanup only. It cancels and joins its tasks
on shutdown. Unacknowledged work becomes `unfinished` on inspection, never
an automatic retry.

For `queue_full`, wait for progress before reviewing missed items. For
`index_limit` or `history_limit`, check the limits above. For `interrupted`,
restore storage and review remaining work. For `reindex`, preview the
reindex selection. A damaged ledger returns `index_unavailable`. Without a
trustworthy ledger, remove the affected grant and enroll afresh if desired,
then explicitly review history. An absent record alone never authorizes an edit.
Other provider and storage issues use the recovery table above.

See the [bounded index model and counterexamples](formal/memory-index/README.md).
