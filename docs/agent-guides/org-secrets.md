# Org secrets backend v1 (Slices A, B and D)

Founder THR-400 seq35/38: each org stores encrypted values on this machine.
Names and update times stay visible while locked, and Delete still works.
New/Replace require the OS key. Slice C owns the Settings page; D1 adds
content admission and D2 adds saved-output masking. Session diagnostic tails,
saved failure notes and errors retain the exact values delivered to that invocation
and also mask current-org values; this is best effort, not a guarantee
against transformed, partial or deliberately disclosed values.

The shared OS account is the trust boundary. Agents, dependencies and commands
under that account can read injected values. This provides no team/org process
isolation or use-only guarantee. Never print, echo, log, commit or put values in
callback text. Names alone appear in session framing. Changes apply to new
processes; running processes and their existing descendants retain their copies.

The bundled [org-secrets skill](../../runtime/skills/bundled/org-secrets/SKILL.md)
provides practical names-only discovery and command examples. It is a mandatory
system contract for every agent in task, thread, wake, dream, schedule and
bootstrap contexts, including workspaces without repositories; no opt-in is
required.

## On-demand agent access (THR-400 seq65)

Use `$NAME` inside the consuming command when present. Some executors such as
dsh scrub names containing KEY/TOKEN/SECRET/PASSWORD. For absent variables,
`happyranch secrets list` prints current names only, sorted, one per line;
an empty store prints zero bytes. It does not read the keyring, decrypt values
or create a fetch audit. Readable metadata can therefore be listed while locked.

Fetch a value inside the authorized consumer, with tracing and verbose
credential output off:

```sh
curl -H "Authorization: Bearer $(happyranch secrets get SERVICE_TOKEN)" https://api.example.com/resource
```

Never run `secrets get` standalone into a tool result/transcript. Check failures
before the consumer proceeds with an empty credential. Shell substitution strips
trailing LF bytes. For exact byte capture in a Python consumer:

```python
import subprocess
credential = subprocess.check_output(["happyranch", "secrets", "get", "SERVICE_TOKEN"])
# Supply credential directly to the SDK/consumer without printing or saving it.
```

If a name is unknown, ask the founder to add it in **Settings → Secrets**;
never request its value in a thread. Each fetch reads the current store, so
New/Replace/Delete affect the next fetch in the same live session. Already
inherited process/descendant copies remain independent. A retained usable daemon
key permits fetch after the backing keyring locks; a cold/unreadable key refuses.
Jobs cannot fetch: neither standalone nor task-owned job records establish a
live agent binding. Existing job environment inheritance is unchanged.

The CLI uses the existing file-based daemon bearer and
`HAPPYRANCH_RUNTIME_SESSION_ID`, which survive dsh's filter along with
`HAPPYRANCH_DAEMON_HOME` and `HAPPYRANCH_ORG_SLUG`. The daemon resolves exactly
one current task session or live thread admission across loaded attachments.
Stale/terminal/cancelled, ambiguous or replaced bindings refuse; pending thread
rows alone do not authorize a read. `--session-id` is authoritative over the
ambient SID even when empty/stale; it never falls back. Optional
`--invocation-token` must match the same live thread owner. `--org` is only an
assertion against the resolved org (mismatch exits 2). Ambient org/agent hints
confer no identity or tenant authority. The shared OS-user boundary remains:
copying valid live agent proof is not malicious-job isolation.

Fetches release binding/move/database leases before reading the current store,
then revalidate the same live binding and protect it through audit commit and
return. Revocation or thread end during the store read therefore refuses bytes.
Cache, store-mutex and file-lock acquisition share a two-second store budget;
contention returns the existing unavailable-store result (exit 4), audited when
the binding remains live and the audit sink works. Bounded fetches use the
loaded org's initialized store and never start a cold keyring probe themselves.

CLI-only POST `/api/v1/secrets/get` and `/api/v1/secrets/list` carry proof in
their bounded body, never the URL. Get returns exact UTF-8 value bytes as
`application/octet-stream`, without an added LF; list returns only `{names:[...]}`.
Both use existing bearer and remote default-deny policy and no-store responses.
The CLI buffers/validates the response before any stdout. It never retries a
transport failure. Exit codes are 0 success; 2 invalid/reserved name, binding,
bearer/policy or org assertion refusal; 3 unknown name; 4 locked/unavailable store
or failed audit; 5 unavailable daemon/discovery/transport or malformed protocol.
Every failure has empty stdout; stderr uses fixed text plus at most the validated
variable name, with no org, actor, SID, exception or response body.

Every authenticated, policy-admitted get reaching the handler commits
`org_secret_fetch` before release, including refusals where the audit sink works.
Outcomes are `read_authorized`, `invalid_request`, `invalid_name`, `reserved_name`,
`binding_refused`, `org_mismatch`, `unknown_name`, `key_locked`, `store_unavailable`.
Payload keys are `name`, `outcome`, `org_slug`, `agent_id`, `session_id`, `task_id`,
`thread_id`, `invocation_id`, `binding_reason`; values and their digests are absent.
Bound requests use their actual org DB and TASK/THR scope. Unverified requests use
`runtime-audit.db`, empty generic scope, actor `unknown` and null identity fields.
Audit failure returns no value; a committed read event proves authorization/read,
not delivery or consumption. Local CLI and pre-handler refusals cannot promise
an audit. List requires no audit.

Existing content refusal and saved-output masking remain unchanged. Masking knows
current-store and launch-delivered values; a value first fetched after launch,
then replaced/deleted, may remain unmasked in later diagnostics. Do not print it
or rely on masking to prevent disclosure. Automatic fetch records contain no
values regardless of that limitation.

## Storage and key custody

`<runtime>/orgs/<slug>/secrets/` is 0700; the fixed lock, encrypted JSON and
temporary publication files are 0600. It is outside workspaces, repos, KB and
threads. Values use AES-256-GCM, random 96-bit nonces, with org path, name,
update time and record revision authenticated as additional data. Writes lock a
stable no-follow inode, publish a complete encrypted snapshot using same-directory
atomic replace and fsync. No plaintext-value/key file or subprocess argument is
used. The metadata/operation receipts contain no values or value-derived digest.

Linux uses `secretstorage` against the default login Secret Service collection,
without creating a collection or prompting to unlock it. macOS uses the explicit
`keyring.backends.macOS.Keyring` adapter pinned to `login.keychain-db`; plugin
discovery and alternative/file backends are never used. `cryptography` supplies
AEAD. The per-org keyring account is a digest of the canonical org root, so two
runtime installations with the same slug have separate keys. Copying/moving an
org is not a secret migration; exports explicitly exclude this root.
The current shipping portability service exposes preflight/reconciliation only,
not an archive exporter. Its classification excludes `secrets` with the named
reason `org_secrets_reentered_on_new_machine`; any later exporter must consume
that classification and require secrets to be entered again on the destination.

Startup probes read a key into memory without creating one. Once loaded, the
daemon retains it if the backing keyring locks. Missing/denied/locked backend
means `locked`; key-status and the existing periodic native-discovery tick
re-probe. A key is created only during the first New with no prior encrypted
store. Independent writers serialize first-key creation. A key left by a failed
first publication is reused; inaccessible existing keys/stores are never
overwritten. Last-delete retains the encrypted-store/receipt history and key;
it removes the session hold even if that key is inaccessible.

Dependencies are locked in `uv.lock`. Linux's system `/usr/bin/python3 -I`
desktop wrapper execs `bin/happyranch-daemon`, which execs the payload's
`python/bin/python3 -I -m runtime.daemon`. The payload builder installs all frozen
production dependencies into that interpreter; system-Python packages are not a
substitute. macOS's PyInstaller spec explicitly includes the lazy Keychain
backend. Installed old payloads without these dependencies need a rebuilt
release; dependency/source delivery is not deployment or packaged acceptance.

## Packaged startup and lock state

The opted-in Linux user daemon starts through `graphical-session.target`, after
desktop/PAM login on integrated desktops, and survives target shutdown/logout
with linger. Reboot before graphical login, SSH-only login and nonintegrated
desktops do not automatically start it. Explicit app launch/Start still works.
An upgrade's old default-target boot link remains until explicit Settings Repair;
it reports Partly on and an orderly window close can stop the attached service.
Custom or uncertain activation topology requires operator review. See the
[keep-running contract](../operations/linux-release-handbook.md#keep-running-after-logout).

The foreground child preserves only the inherited `DBUS_SESSION_BUS_ADDRESS`
in addition to its existing whitelist; no guessed bus or plaintext key fallback
is added. PAM login/graphical-target activation does not guarantee that the
keyring unlocked. Locked-at-start still holds secret-needing sessions and permits
metadata/Delete. A previously loaded in-memory key survives backing-keyring lock;
real GNOME logout/D-Bus restart and keyring qualification remain platform checks.

Mac uses the existing app-owned child. It has no daemon LaunchAgent/RunAtLoad or
automatic login launch; Quit stops its owned child and keep-running remains
unavailable. The explicit login Keychain backend and both frozen daemon/CLI
closures require native Mac qualification. Linux payload checks import the locked
crypto/SecretStorage graph from the payload interpreter, perform synthetic AES-GCM,
and exercise the same operation under the existing MDWE venue. Wheel originals
remain in the notice inventory; these checks never access a real keyring.

## API consumed by the later page

All paths below have prefix `/api/v1/orgs/{slug}` and retain the existing master
bearer requirement. All responses, including errors, carry `Cache-Control:
no-store`. These Settings routes never return values. Secrets is local-only: the existing
connector default-deny refuses every route below with HTTP 403 `unclassified_denied`,
including list, key-status and operation outcomes. The native config-write
policy and connector allowlist are unchanged. On a remote target the later
frontend shows the named unavailable state **Change this on {Host}** without
calling these routes. Any 403 from a Secrets route, regardless of error code,
is a not-sent refusal: keep drafts,
show no failed-save copy and never automatically retry.
No new peer/header-based trust mechanism or listener/bearer change is introduced.

Create and Replace retain the unsent draft revision while a pending save
holds navigation. A known no-send or definitive refusal changes the hold
directly to the named Keep editing or Discard prompt. Keep restores the form.
The owner registry tracks the value's edit count and excludes its contents.
Delete has its own confirmation recovery. An unknown sent result stays held.

| Method / path | Input | Success |
| --- | --- | --- |
| GET `/secrets` | none | 200 `{key_state, revision, secrets:[{name,updated_at,revision}]}` |
| POST `/secrets` | `{name,value}` | 201 `{name,updated_at,revision,operation_id}` |
| PUT `/secrets/{name}` | `{value}` | 200 `{name,updated_at,revision,operation_id}` |
| DELETE `/secrets/{name}` | none | 200 `{name,deleted:true,revision,operation_id}`; works locked |
| POST `/secrets/key-status` | none | 200 `{key_state,hold_reason:null|"org_secrets_locked"}` |
| GET `/secrets/operations/{operation_id}` | none | 200 committed receipt or `{operation_id,outcome:"unknown"}` |

Every CRUD mutation requires one `X-Secret-Operation` header containing a fresh
canonical lowercase UUID. The frontend allocates it **before** its single send
and retains it with the original target/org owner. A committed receipt is
atomically saved with the mutation and contains `outcome:"committed"`, action
(`create|replace|delete`), name, revision, and updated_at or deleted. It remains
authoritative for that operation after an intervening mutation. Reads never
replay the write, recreate a deleted secret or compare a saved value. Reusing a
retained operation ID returns 409 `operation_reused`, without applying anything.

The last 256 committed receipts per org are retained. An unobserved/evicted ID
returns **unknown**, including after a request lost before commit; it never
asserts no effect or licenses replay. Timestamps/list state alone cannot settle
an unknown replacement. This is same-authority outcome observation, not a
per-user receipt owner or a new identity/authentication system. The TS mirrors
send mutations once (`replayOnUnauthorized:false`) and expose outcome reads.

Errors use the existing client envelope `{detail:{code,message}}` with closed
messages, never body/validation/dependency exception text. Codes include:
422 invalid_name/reserved_name/empty_value/invalid_value/invalid_request/
invalid_operation_id; 413 value_too_large/environment_budget_exceeded;
409 secret_exists (message directs to Replace)/operation_reused;
404 secret_not_found; 423 key_locked; 503 store_unavailable.
Remote connector policy returns 403 `unclassified_denied`. Metadata and Delete
do not re-read the OS keyring or prompt. Malformed ciphertext holds delivery;
structurally unreadable metadata safely refuses rather than guessing a list.

## Name, value and environment limits

Names are **uppercase ASCII only**, a whole-string `[A-Z_][A-Z0-9_]*` match,
1–128 characters. Lowercase is invalid_name, never silently normalized.
Duplicate and reserved checks case-fold; duplicates direct to Replace.
Trailing LF/CR, embedded newline, equals and NUL are invalid names.
Values are 1–65,536 UTF-8 bytes, NUL-free; multiline and whitespace are
preserved exactly. There are at most 128 secrets and 131,072 aggregate bytes
including names, equals and terminators. A new-process environment also reserves
half the OS ARG_MAX for arguments/pointers/wrappers, capped at 1 MiB of env.
Excess refuses before provider spawn with a closed environment-budget code.

Reserved prefixes (case-insensitive): `HAPPYRANCH_`, `ANTHROPIC_`, `OPENAI_`,
`CLAUDE_`, `CODEX_`, `OPENCODE_`, `PI_`, `UV_`, `PIP_`, `DYLD_`, `BEDROCK_`,
`VERTEX_`, `GOOGLE_CLOUD_`, `AZURE_OPENAI_`, `LC_`, `PYTHON` (all names starting
with PYTHON), `NODE_`, `LD_`, `BASH`, `ZSH`, `GIT_`, `NPM_CONFIG_`,
`CURL_`, `OPENSSL_`, `GCONV_`, `GLIBC_`, `MALLOC_`, `NSS_`, `RUST_`,
`CARGO_`, `RUSTUP_`, `RUSTC_`, `BUN_`, `V8_`, `GH_`, `GITHUB_`, `SSH_`,
`GPG_`, `GNUPG`, `GNUTLS_`, `LESS`, `GO` and `PERL`.

Reserved exact names: PATH, HOME, SHELL, USER, LOGNAME, PWD, OLDPWD, SHLVL, _,
TMPDIR, TMP, TEMP, PYTHONDONTWRITEBYTECODE, PYTHONPATH, PYTHONHOME,
PYTHONSTARTUP, PYTHONINSPECT, VIRTUAL_ENV, XDG_CACHE_HOME, XDG_CONFIG_HOME,
XDG_DATA_HOME, XDG_RUNTIME_DIR, NPM_CONFIG_CACHE (including npm_config_cache),
NODE_COMPILE_CACHE, NODE_OPTIONS, GOCACHE, DBUS_SESSION_BUS_ADDRESS, LD_PRELOAD,
LD_LIBRARY_PATH, GOOGLE_API_KEY, GEMINI_API_KEY, GROQ_API_KEY, XAI_API_KEY,
MISTRAL_API_KEY, DEEPSEEK_API_KEY, AZURE_API_KEY, AWS_ACCESS_KEY_ID,
AWS_SECRET_ACCESS_KEY, AWS_SESSION_TOKEN, AWS_PROFILE, AWS_REGION,
AWS_DEFAULT_REGION, LANG, LANGUAGE, TZ, ENV, SHELLOPTS, PS4, IFS, CDPATH,
GLOBIGNORE, PROMPT_COMMAND, ZDOTDIR, FPATH, SSL_CERT_FILE, SSL_CERT_DIR,
REQUESTS_CA_BUNDLE, CURL_CA_BUNDLE, PS1, PS2, PROMPT, RPROMPT, EDITOR, VISUAL,
PAGER, RUSTFLAGS, RUSTDOCFLAGS, GODEBUG, GOTRACEBACK, GOTOOLCHAIN, GOENV,
GOFLAGS, GOPROXY, GOSUMDB, GOWORK, GOMODCACHE, GOROOT, GOPATH, SSLKEYLOGFILE,
DEBUG and GITPERLLIB. The reserve owner is
`runtime/org_secrets/names.py`. This intentionally includes whole interpreter,
loader and shell families: startup diagnostics can emit an invalid control value
before any agent code runs. API `reserved_name` copy identifies these control
classes; no input value is included. Delivery independently validates every name;
a legacy now-reserved record closes admission, never injects its value.

The owned inventory is `_ENV_VARS_TO_STRIP`, `_WORKSPACE_CACHE_ENV_DIRS` and
`_callee_env` in `runtime/orchestrator/executors.py`; scratch TMPDIR/TMP/TEMP
and HAPPYRANCH sidecars in `task_scratch.py`; env overlays in `isolation.py`,
`linux_systemd.py` and `macos_process_group.py`; builtin adapter launch wrappers
in `runtime/adapters/`; and Linux desktop `child_environment` plus
`packaging/linux/build-payload.sh` launcher generation. These own PATH, HOME,
LANG/LC_*, HAPPYRANCH_*, PYTHON*, UV_*, VIRTUAL_ENV, cache and scratch names.
The reserved-name keeper checks runtime assignment shapes and independent
interpreter/locale/loader controls, including PYTHONWARNINGS and LC_ALL. Git's
entire GIT_* namespace (including trace destinations), npm configuration,
curl/OpenSSL diagnostics/configuration, glibc conversion/tunables/allocation
controls and NSS controls are reserved as families. This is a launcher/tool
inventory, not a list of known offending examples. Rust-based CLIs, opencode's
Bun runtime, V8, GitHub CLI, Go tools, SSH/GPG/TLS helpers and pager/editor
controls also have reserved diagnostics/configuration families or exact controls.

Final launch environments carry only their own in-memory masking custody; no
org-wide value scan or value log is used. Full diagnostic streams are masked
before tail truncation, and parsed executor diagnostic fields, parser warnings,
exceptions and supervisor error text are masked before runtime persistence.
Contained launches use the final spec's values, even after a store replacement.
The active scope is dropped at invocation exit; original attempt cleanup callbacks
retain only that attempt's bounded custody. Later sessions do not inherit it.

## Content admission

Runtime-mediated authored posts use a current-value snapshot for their attached
org. Matching is an exact UTF-8 substring comparison at every legal nonempty
length, including one byte. Case, whitespace, Unicode normalization and line
endings are preserved. Decoded fields are independent; unrelated fields are not
joined to manufacture a match. A short or common value can prevent ordinary
posts. Use **Replace value** in Settings > Secrets to change that value.

Admission reads the authoritative store once for the whole command. New
admissions after Replace/Delete use the new current values; a command already
admitted can finish with its original snapshot. Running sessions can retain old
values, which the current-only post guard no longer matches.

A genuinely unreadable `key_locked` store allows posts without matching. This
is a protection gap, including for old running sessions. A usable retained
in-memory key continues matching after the backing keyring locks. Other store
failures close admission with HTTP 503 `store_unavailable`.

A matched authored command is refused before its first content write or
downstream effect, without adding a refusal audit row. The fixed response is
HTTP 409 with `Cache-Control: no-store`:

```json
{"detail":{"code":"org_secret_content_refused","message":"This content may contain an org secret. Remove sensitive content before posting. Short secret values can match ordinary text. Replace the value in Settings > Secrets."}}
```

The Chinese copy is: 此内容可能包含组织密钥。请移除敏感内容后再发布。较短的密钥值也可能匹配普通文本。请在“设置 > 密钥”中替换该值。
No rejected text, secret name, match location or count is returned. Keep an
unsent draft for correction; do not report a successful save or replay it
automatically. Fixed protocol text and the redaction marker are constants;
single-character values may also occur incidentally in those constants.

The B2 thread-file operation routes retain this exact refusal envelope and
no-store header for metadata and streaming file admission. Their request-only
handlers own strict 64 KiB JSON and bounded raw chunk ingress; they bypass the
legacy multipart/generic-validation adapter, never the secret matcher. One
snapshot remains pinned across both passes. See [B2 wire contract](contracts/thread-file-uploads.md#b2-http-routes-and-wire-types).

A refused change may still leave the normal per-change lock bookkeeping
record, never the content. Authored request content is checked before the
native-writer reservation. A retained-source refusal inside an existing
validation interval leaves only the same reservation/settlement actions as
that owner's ordinary refusal, with no business content or capability change.

`happyranch init-agent` checks all targets before starting its stream. A
retained match returns the common 409 with no workspace mkdir or audit rows.
If a definition changes after that admission, the first fresh read inside the
writer checks it before mkdir or the `starting` event. A match stops that agent
with HTTP 200 and the existing SSE data event:

```text
data: {"agent":"<agent>","phase":"error","detail":"org_secret_content_refused"}
```

There is no `done` or `all_done`; the CLI exits nonzero. This read-only refusal
settles normally. A later match on the post-clone reread prevents prompt
materialization, with the owner's existing post-effect uncertainty disposition.
Completed earlier agents in a bulk init remain completed.

Direct-connect retained authored inputs are checked before planning, retry
claim or probe. An adapter whose reported version contains a stored secret
value is rejected at probe; replace the secret or the adapter version. Canonical
and exactly compared probe fields are never masked. Their rejection uses the
existing terminal probe-failure transition, without publishing an adapter or
changing the provenance comparisons. Non-compared probe free text uses
`[REDACTED_ORG_SECRET]` in its saved/public projections.

This safeguard covers runtime-mediated content. Arbitrary same-user files,
provider-owned storage, arbitrary transformed/encoded values and historical saved content
remain outside this exact-match admission guarantee. Saved-output masking is a
separate boundary from refusing authored input. Documented JSON escapes and
workflow base64 document carriers are decoded at their native admission boundary;
that schema-defined content is checked without changing canonical bytes/digests.
Multipart uploads stage at most five 10MiB files in RAM before any disk spool,
attachment allocation or shared-artifact lookup. Attachment bytes are checked
regardless of MIME. The dormant P4 [upload foundations](contracts/thread-file-uploads.md)
add a RAM-only whole-file checker under one immutable snapshot, with carry across
2 MiB network chunks and matcher windows. It admits no persisted file metadata,
manifest, attachment ID or file bytes before clean EOF, and produces a compact
length/hash receipt so pass-2 chunks can be verified before writes. The usable
retained-key and genuinely locked policies above remain unchanged. This is not
yet an HTTP upload protocol: the synchronous A2 domain service now implements
durable custody, byte/custody deadlines and live-process cleanup. HTTP entry
points and restart recovery are pending, and large uploads stay off. A new send still
requires its own fresh current snapshot; an old upload receipt is not send
admission. An authorized download of already
accepted private or shared bytes does not rescan secrets, acquire upload
admission, rewrite historical metadata or infer expiry/deletion from a later
secret match. The [attachment reader floor](contracts/threads-and-naming.md#attachment-reader-floor-thr-413-p1)
streams those reads with bounded identity checks; referencing bytes in a new
send still requires the existing current-snapshot admission and small-file caps.
Retained titles and authored metadata copied into a new
memory/KB index or adapter audit are checked before the compound write.
Memory admission counts files, including MEM and LRN siblings sharing an ID.
A slug change retains the file’s MEM or LRN number even for historical date
IDs. Before directory creation or thread composition, migration checks its own
index in rewritten destination order, excluding evicted entries, even when
reflections follow. Preview and apply resolve duplicate numbers within a
prefix by ascending destination filename. KB admission replaces or removes
only the destination path, keeping other files with the same slug. This applies
to direct writes and each intermediate index during immediate KB publication
at dream completion, before any submission takes effect. Ordinary stored
YAML dates use ISO strings, including in headings. Manual compaction checks
both the existing projection and the post-eviction index before any note write,
then verifies the persisted listing before publishing it.
Dream completion and memory imports check the retained index and every intermediate
reflection index, including topic headings and inline compaction, before creating a founder thread or
reserving an import. Dream previews use ISO import times and reserve the
filenames of projected compaction copies for later slug checks.
Memory previews/writes share one command clock and the
same compaction configuration; preview uses the native eligibility/protection
rules without evicting or auditing. KB submissions publish immediately across the org. Before even staging private owner proposals, a dream checks all input fields including rationale, allocated names, exact stamped YAML and body bytes and each intermediate and final KB index against the same command snapshot. KB maintenance takes one fresh admission snapshot per command after authority checks. Preview checks plan fields, evidence, selected files, parsed fields and the projected index. Import also checks candidate fields, allocated names and serialized files. Apply checks the confirmation reference, proposed audits and intermediate indexes. Before any archive write, cleanup checks the exact bytes, manifest and each same-operator restore payload, including its keys and canonical JSON. Cleanup also checks the index that each individual restore would produce after the batch. A known match rejects the whole batch without moving a file, changing the index or writing an audit row. Recheck on every apply or restore, even after a clean preview. Refusals expose no matching material. Direct adds and updates also check serialized entries and projected indexes. A match returns 409 `org_secret_content_refused`. A refused dream leaves KB files, memory, threads, audits and dream state
unchanged; a clean retry creates one founder thread. Saved Todo briefs, then legs
and workflow inputs are checked again before a new copy is materialized. Native owner failure
and settlement paths retain their existing disposition; no replay is added.
Conformance errors use fixed categories; invalid attribute fields use the fixed
`body` error path, and KB duplicate errors omit retained titles/candidates. KB search warnings and
default-team conflict/readiness diagnostics use fixed categories while retaining
their original status and committed/ready facts.
Guest MCP messages retain their separate JSON-RPC protocol and principal; they
are outside this authored-post refusal guarantee.

Completion and decision controls exempt only declared routing/proof fields at
their exact schema paths and declared container/scalar types. A malformed array,
object or proof field loses all exemptions below that path and is scanned in full.
Extra members and arbitrary maps are scanned, including
keys named `proof` or ending in `_id`, `_digest`, `_sha256` or `_base64`. Original
reference/proof bytes are never rewritten. An accepted callback is historical:
normal consumption and recovery do not rescan its text against newer values.
This also applies to fanout decisions/join context, sequential result acceptance
and Distill result reconciliation. New retained-definition or future-chain copies
keep their own admission checks. Saved diagnostic projections are independently
masked without changing accepted result or proof bytes.


The boolean matcher scans in 256KiB blocks with at most 128 stored values
(131072 aggregate value bytes), retaining at most 65535 boundary bytes. Large
HTTP upload/post adapters stage and scan large payloads off the event loop;
existing synchronous domain writers retain their original serialization. This bounds incremental matching work
and buffering, without promising a latency threshold or shrinking accepted posts.
Saved-output boundaries are described below; authored content is still refused,
rather than rewritten and accepted.

## Saved-output masking (D2)

Every nonempty current value matches, including short values and exact UTF-8 or
multiline byte sequences. Masking replaces unions of overlapping original spans
with `[REDACTED_ORG_SECRET]`; session diagnostics retain Slice A's `[REDACTED]`
marker and delivered-value custody through cleanup. Replacement bytes are not
searched again within a masking pass. There is no historical value registry or
rewrite of previously saved content.

| Runtime-owned output | Boundary |
| --- | --- |
| Job `.out`/`.err`, heads and events | Mask before each first append or projection; source bytes still drive counts and output-cap termination. EOF/cap/cancel flush sanitized carry. |
| Thread, dream, wake and schedule Markdown, including temporary files | Mask decoded prose before serialization and scan the final rendered prose plus formatting boundaries before any write; attachment display names are masked before inline-code escaping. Explicit canonical regions and identity references stay exact. |
| `task_history.md` and dashboard projection | Mask prose before newline replacement/truncation or serialization; task history also scans final formatting boundaries. Routing IDs, flavor, status, refusal codes and counters stay exact. |
| Session/executor/cleanup and producer error diagnostics | Mask saved diagnostic text, preserving original outcome/classification and delivered values. Org DB diagnostics use published immutable snapshots without acquiring a store lock under the DB writer. |
| `usage_raw_json` and session-end usage audit projection | Mask decoded text leaves (and textual keys) of valid usage JSON; mask the complete raw fallback before its existing truncation. Counters and model classification come from original input. |
| Local Final initial action/command/observation diagnostics and sequential callback findings | Construct closed diagnostic categories before any receipt write. Preserve exit, success, effect uncertainty, selection, reservation, timestamps and consistent new proof/digest bytes. No CLI key read or historical receipt rewrite. |
| Python/Uvicorn formatted logs | Daemon `main()` installs `install_closed_secret_logging()` immediately after initial `logging.basicConfig`, before the first startup record or org/key work on native, frozen and service launches. It closes output before a usable published snapshot, without key/store I/O in formatting; later Uvicorn handlers remain covered and access output contains method, route template and status, never literal target/query. |

The streaming masker keeps at most `L-1` raw boundary bytes, one next-hit heap
candidate per value, and coordinates for an open overlap union. An arbitrarily
long overlapping match does not retain its beginning. A pending revision window
uses the old and latest snapshots, then drops the old set. Completed output is
not revisited. Writes/publication are awaited before reading ahead. Cancellation
retains the one read chunk and awaits its same owned snapshot refresh before
feeding it exactly once; that result still governs revisions and unavailable
closure. Cancellation at publication, including EOF or repeated cancellation,
finishes the same masker iterator and sanitized carry before propagating. File
and head bytes commit before publication; an interrupted event is not retried
because its delivery may already have happened. No detached sink queue is used.
Newline-free job events use bounded fragments of at most 256KiB, preserving complete UTF-8
characters; the saved byte stream retains its clean suffix. Output expansion can
exceed the source-byte caps, including dream transcripts whose original input
size remains the admission rule. No strict sanitized-file-size or latency
guarantee is made.

Store-unavailable diagnostics close to an input-free category. Truly locked,
unreadable values cannot be matched; retained usable keys continue matching.
The logging helper remains closed when an attached org lacks a usable snapshot.
Per-format replacement tokens preserve actual replacement provenance across
interpolation; a source-spelled `[REDACTED_ORG_SECRET]` remains searchable text.
Canonical native/guardian sidecars, IDs, CAS fields, proof bytes and audit scope
columns are not generically masked. Native decisions consume original facts.

Explicitly **not covered**: provider-managed transcripts (including Claude JSONL
and other local/remote provider homes); arbitrary tool-created workspace, repo
or task-output files; native writes outside Python logging handlers; older
saved content; transformed/encoded/partial values outside documented schema
decoding; and truly locked/unreadable values. OS dumps/swap and external proxy or
network logs remain outside these runtime-owned sinks. Runtime log formatting is
not interception of arbitrary same-user tools. Native `python -m runtime.daemon`,
the PyInstaller daemon, the systemd service and Mac app launches share the guarded
`main()` startup. C41 cold-start proof captures Python/Uvicorn output from its
first startup record; outer launcher diagnostics and helper-owned native streams
remain separate from that coverage.

## Session coverage and holds

| Path | Delivery / admission |
| --- | --- |
| Claude, Codex, opencode, pi | Shared `_callee_env`, both native launch specs and direct launches |
| Custom adapter | Same environment on contained and uncontained paths; values never enter AdapterInput |
| Task/subtask | Queue admission and `Orchestrator.run_step` defer before native preparation; durable task state survives restart |
| Thread, including delta/resume/fallback | Existing thread owner safely defers before FIFO/preparation; runnable-token rediscovery retains original invocation |
| Wake/schedule/dream | Existing native producer ownership records safe no-launch deferral; scheduler rediscovery retains original source/SID |
| Local jobs | No additional org-store injection; existing inherited env/scratch rules remain |
| remote_jobs | N/A: contracts-only, no shipping runner; no injection promised |

New contained thread/wake/schedule/dream processes select one current snapshot
at final launch admission, after host/provider capacity waits and before native
commitment. Values, key readiness/hold, names framing and the complete thread
prompt bound use that same snapshot. New/Replace/Delete committed during a wait
therefore affect the admitted child; existing children retain their copies.
Every thread phase re-bounds the actual shared preamble plus body, trimming only
optional history and refusing oversized mandatory context. Direct launch attempts
also select after provider waiting. Expected prompt/environment admission
refusals before backend launch abandon preparation and settle as ordinary closed
failures; they create no native attempt or cleanup uncertainty. On passthrough,
the exact owner can settle an already-committed attempt only with proof that
Popen/on_started never happened. Failed abandonment and preexisting uncertainty
remain sticky; a clean refusal permits startup recovery of a later queued reply.
Authoritative runtime/cache/scratch settings
are applied afterward. Stored reserved names fail
closed. Context lookup uses the canonical org workspace, not a global slug
lookup across runtime installations. Orgs with zero configured secrets never
hold. A locked key never creates an ExecutorResult crash, consumes a callback
or advances thread delivery. Unlock/last-delete permits only otherwise eligible
work: Pause, cancellation, terminal/live/unknown owner and native dedup gates
retain authority. The existing 5-second thread discovery tick probes key state
and republishes deferred task hints; other producers use their existing scheduler
cadence. Re-probe is not synchronous proof that an agent has launched.

`store_for(org_root).current_values()` is the single in-memory current-values
hook for Slice B. It raises a closed error if values cannot be decrypted. It has
the audited agent CLI retrieval described above. Tests and real-platform qualification are separate;
see the task cases/evidence ledger and the [bounded formal model](../specs/formal/org-secrets/README.md).
