# Memory Settings connection and consent

THR-438 #123–125. Each installed org starts off with no selected agents,
including upgrades with existing credentials. This server slice records local
consent only. It has no Memory Settings UI, automatic sends, indexing, history
processing or changes to keywords, prompts, telemetry, audit or launch.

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

All six browser operations below have the same local owner and org requirements.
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
| POST `/test` | The explicit exchange above. Only this action contacts the provider. |
| POST `/confirm` | Send `revision`, `proof`, observed `dimensions`, the unchanged provider input as `selection` (omit the Test-only revision inside it) and the full explicit `agents` list. Rechecks locally, saves the credential and replaces the selected set. Also used for rotation and switching. |
| POST `/change` | Send `revision` and a strict superset of current IDs as `agents`. Additions keep the current connection and all continuing grants. |
| POST `/remove` | Send `revision` and one enrolled permanent ID as `agent`. Revoke its grant. Last removal disables. |
| POST `/disable` | Send `revision`. Discard all grants and the saved credential. A fresh disabled record invalidates stale revisions. |

Writes return the same safe status. When `issue` is `storage_unavailable`, the
empty projection means access failed. Restoring access can reveal the previous
connection. Never assume it was deleted. A missing setup starts off. A damaged
or unreadable snapshot never provides active authority.

Before confirmation show the exact destination, potential charges and selected
agents. Explain that future sharing would cover new active private note titles
and text, and eligible ordinary task briefs only with a usable index. Exclude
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
and missing dates cannot move the boundary. A future consumer must separately
prove actual new creation beyond this cutoff, current ownership and revision.
Imported or ambiguous notes do not acquire authorization from their numbers.
Renames keep permanent IDs. New agents never join automatically. A changed
provider, region, exact URL, model, width or key renews every selected grant.
Rejoining after removal or disable starts with a fresh grant even with the same
connection. No DB lock spans provider or OS service calls.

See the [bounded lifecycle model and TLC controls](formal/memory-consent/README.md).
