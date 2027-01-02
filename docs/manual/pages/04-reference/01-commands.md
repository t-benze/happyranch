# Commands

Every per-org command takes `--org <slug>`; container-level commands do not.

## Multi-org operation

A runtime container can host multiple orgs side by side. Per-org commands take `--org <slug>` (or honor `HAPPYRANCH_ORG_SLUG`). Container-level commands operate on the container as a whole.

```bash
happyranch orgs                                              # list orgs in the active container
happyranch orgs init my-other-org --from /path/to/example    # materialize a second org
happyranch use ~/another-runtime                             # switch which container the daemon serves
happyranch orgs unload <slug>                                # detach an org (does not delete files)
```

Slug resolution for per-org commands: explicit `--org <slug>` flag > `HAPPYRANCH_ORG_SLUG` env > auto-infer (only if exactly one org exists in the container) > error.

Exception: `happyranch secrets get NAME` and `happyranch secrets list` resolve
the org from a verified live task/thread runtime session. Optional `--org` only
asserts that org; `--session-id` overrides the ambient runtime SID without
fallback. List prints names only. Consume get inside the command needing the
value, never standalone into tool output; get adds no LF. Jobs cannot fetch.
For a missing name ask the founder to add it in Settings → Secrets, never to
send its value. See the [org secrets guide](../../../agent-guides/org-secrets.md).

### Runtime layout

```
<runtime>/
|-- happyranch.yaml                           # container marker (schema_version: 2)
+-- orgs/
    +-- <slug>/
        |-- happyranch.db                     # per-org SQLite
        |-- org/                       # editable org content (you can hand-edit this)
        |   |-- charter.md
        |   |-- escalation-rules.md
        |   |-- teams.yaml
        |   |-- config.yaml            # optional org-level overrides
        |   +-- agents/
        |       |-- <name>.md          # active agents
        |       +-- _pending/<name>.md # legacy only; offline promotion
        |-- workspaces/<agent>/        # per-agent workspace
        |-- kb/                        # per-org knowledge base

        |-- threads/                   # multi-agent workchannel transcripts
        |-- jobs/                      # JOB-NNN.{out,err,script}
        +-- artifacts/                 # org-shared blob store
```

The files under `org/` are the source of truth for that organization. You can hand-edit them between tasks (e.g., to refine an agent's system prompt) — the next `happyranch init-agent` regenerates the workspace bootstrap accordingly.

## Container-level

| Command | Description |
|---------|-------------|
| `happyranch init <path>` | Create a runtime container and set it as active (slugless) |
| `happyranch use <path>` | Switch the daemon's active container |
| `happyranch orgs` | List orgs in the active container |
| `happyranch orgs init <slug> [--from <example-tree>]` | Materialize a new org |
| `happyranch orgs unload <slug>` | Detach an org from the daemon (does not delete files) |

## Local connection fallback

`happyranch connection status` reports nonsecret platform/role availability
without daemon access. `happyranch connection host --help` lists the Linux host
fallback: `status`, `devices`, `next-device`, `approve-device`, `reject-device`,
`revoke-device`, `enable`, `turn-off`, `create-invite`, `cancel-invite`,
`replace-failed`, `recover-invite`, `retry-policy-renewal` and `refresh-home-address`.
It uses the same fixed native helper as the desktop app, with
zero D-Bus inputs. Mutations require a desktop and fresh system authorization;
headless attempts return `unavailable` / `none` / `nativePermission` without mutation.
Revoke selects interactively on the same bus inside one invocation (32 choices,
120 seconds); there is no `--device-id` or cross-command cursor. Output is closed
nonsecret JSON; post-dispatch loss is unknown and never retried automatically.
Exit 0 means completed read/action or cancelled selection, 1 a closed error, and
2 invalid syntax. An unavailable read observation stays explicit.

`create-invite` delivers a validated invite only to the controlling terminal
(`/dev/tty`); stdout JSON contains only nonsecret fields.
Without a terminal, it refuses before dispatch. `replace-failed` requires a
terminal and shows “Replace failed remote access; existing pairings will be lost”,
then `Continue? [y/N] `; only `y` or `yes` confirms. EOF or any other answer
leaves effect `none`. `turn-off` uses fresh system authorization without an
additional CLI prompt. For lifecycle actions, the helper's initial `accepted`
reply is not completion. The CLI waits for the result of that same call, with
up to 482 seconds for Enable/ReplaceFailed/RefreshHomeAddress, 302 for Disable
and 122 for invite/policy calls. A completed action still reports effect
`unknown`; a lost, invalid or late result reports `outcomeUnknown`, exit 1.
The CLI never retries the action automatically.

On the Linux home computer, run `happyranch connection host refresh-home-address`
after its home address changes, or when status says the last refresh did not
finish. It needs a desktop for system authorization and a controlling terminal
(`/dev/tty`). It warns that remote devices will disconnect briefly, unused
invites will stop working, and approved devices will stay approved. The prompt
is `Continue? [y/N] `, with No as the default. Only lowercase `y` or `yes`
followed by Enter continues; any other answer, EOF or no answer within 120 seconds
leaves the setup unchanged. Continuing requests fresh system authorization
before refreshing the address; you do not supply an address.

The CLI tries to read status again after every Refresh result, including
cancellation and errors. The result alone does not prove the address is current.
When the new status says the address is current and the host is ready, create
a new invite and copy it to the remote device. If the old address was kept,
you can try Refresh again. If the result is unclear, check status first; no
automatic retry occurs. Exit 0 means a completed action or cancellation, 1 means
an error or an unknown result, and 2 means invalid command syntax. A failed
status read does not change that exit code or prove success. Installed system
prompts, real-network use and Mac client recovery have not yet been verified.

Linux `connection client` registers `status`, `accept-invite`, `saved-computers`,
`connect-saved`, `remove-saved`, `disconnect`, `cancel-attempt`, `retry`, `retry-save`
and `health`. Hidden terminal invite entry requires explicit target consent;
saved connect/remove use bounded selection, exact binding reread and confirmation.
On Linux, accept-invite recognizes a unique saved same-home/control-plane/CA/connector
with changed address metadata. The terminal shows the updated control URL, dial IP
and endpoint and requires typing `update` (default Cancel). It verifies the saved
node and live grant without redeeming the invite, then saves/readbacks the updated
record. Failed validation requires separate fresh consent and normal Host approval;
declining update launches nothing. No Client result claims Host-wide invite invalidation.
Real-network C19 acceptance is slice 7 NOT RUN.
Remove confirms only local saved-access deletion.
No invite/device/path/credential flags exist. Login-keyring custody and explicit
session-only warnings apply. Connections live in the foreground; Ctrl-C/SIGTERM
cancels/disconnects with bounded cleanup and truthful `cleanupIncomplete`.
Authenticated health yields `runtimeReachable` and a terminal-only loopback URL;
loaded RELEASE UI is unverified, so CLI never reports Connected. Separate control/
retry/health actions return `unavailable/notOwned`, effect none, exit 1. Status
observes only this invocation, not global health. No new IPC or GUI/other-process
control exists. Mac host and Mac Client CLI are deferred/unavailable.
See the [Linux release handbook](../../../operations/linux-release-handbook.md#linux-host-cli-fallback-slice-5a).

## Per-org

| Command | Description |
|---------|-------------|
| `happyranch run --org <slug> --brief "..."` | Submit a task. The team manager decides the approach. |
| `happyranch run --org <slug> --team TEAM --brief "..."` | Route a task to a specific team |
| `happyranch run --org <slug> --brief-file PATH` | Read the task brief from a file (multi-line briefs); mutually exclusive with `--brief` |
| `happyranch tail --org <slug> TASK-ID` | Stream live events for a running (or historical) task |
| `happyranch details --org <slug> TASK-ID [--full]` | Task details. `--full` skips per-step truncation. |
| `happyranch tasks --org <slug> [--limit N]` | List recent tasks (default: 20) |
| `happyranch init-agent --org <slug> [name]` | Initialize agent workspaces (all or one) |
| `happyranch audit --org <slug> TASK-ID [--json]` | View audit log (or filter by `--agent`, `--action`, `--since`, `--limit`) |
| `happyranch tokens --org <slug> [--task-id X --agent Y --since DATE --limit N]` | Per-session token usage; `--by-agent` / `--by-task` for rollups |
| `happyranch recall --org <slug> TASK-ID [--tree] [--fetch-output]` | Fetch task brief, full subtask tree (`--tree`), and (optionally) output file bodies (`--fetch-output`) |

The CLI does not take a runtime path — every command operates on whichever container is currently active. Use `happyranch use` to switch.

### Checking repository setup

`init-agent` tries configured repositories in order. A failed clone or
fast-forward pull can print `repo_failed`, followed by `repo_ready` for another
repository. If workspace setup succeeds, the CLI still prints `Done.` and
exits 0. A setup exception or invalid readiness marker stops the stream with
`error` and the CLI exits 1.

The CLI prints phases without repository keys. In the original
`POST /api/v1/orgs/{slug}/agents/init` event stream, match each `repo_ready`
or `repo_failed` to its `agent` and `repo`. If you only have CLI output, check
each key in `org/agents/<name>.md` against the agent's `repos/<key>/` directory.
Check for a missing clone, local changes, the current branch and its upstream.
Preserve local work if the histories have diverged.

Before using source, independently match the authorized path and URL to the
literal and effective fetch and push origins. Verify the requested full commit
ID and read that commit. For a current branch, match the advertised full ref
and recheck it at use and handoff. Even a successful pull can follow a different
upstream.

## Founder primitives

| Command | Description |
|---------|-------------|
| `happyranch resolve-escalation --org <slug> --task-id <id> --decision approve\|reject --rationale "..."` | Resolve an escalated task. Approve resumes; reject fails and cascades. |
| `happyranch revisit --org <slug> <task-id> [--note "..." \| --note-file PATH] [--session-timeout-seconds N]` | Spawn a new root inheriting a terminal predecessor's brief. **TTY-gated.** |
| `happyranch enrollments --org <slug> [--status approved]` | List active or terminated enrollment history |

`happyranch revisit` walks any task's lineage to its root and — if the root ended `failed`, `cancelled`, `escalated`, or `completed` — spawns a fresh root inheriting the original brief and team. The old tree stays frozen (read-only history); the new root's manager gets a prompt-header pointer back to it so it can inspect what happened via `happyranch details` / `happyranch audit` / `happyranch recall`. Only humans can trigger it. If a direct or transitive revisit successor is still
live (including blocked or escalated), the command refuses and names that task.
Once successors are terminal, another revisit works normally. An escalated
successor can itself be revisited.

## Knowledge base

```bash
happyranch kb list      --org <slug> [--topic <t>] [--type <label>]
happyranch kb get       --org <slug> <slug>
happyranch kb search    --org <slug> "<query>"
happyranch kb add       --org <slug> --agent <you> --from-file /tmp/kb-<slug>.md
happyranch kb update    --org <slug> <slug> --agent <you> --from-file /tmp/kb-<slug>.md
happyranch kb delete    --org <slug> <slug> --agent <you> --confirm [--as-founder]
happyranch kb reindex   --org <slug>
```

Ordinary memory and KB readers project unquoted YAML dates and datetimes
as ISO strings at any depth. `2026-01-02` stays that string and
`2026-01-02T03:04:05Z` becomes `2026-01-02T03:04:05+00:00`.
Offsets and fractional seconds survive. Quotes preserve spelling. Reads leave
the source bytes alone. Time comparisons use UTC for naive times and date-only
midnight.

Supply Markdown with a fenced YAML header. Only the header uses the following rules.
For add and update, the CLI checks every plain YAML scalar, including nested
fields and list items. `2026-01-02` reaches the server as a string. A plain
`2026-01-02T03:04:05Z` would change to `2026-01-02T03:04:05+00:00`, so quote it.
The CLI also refuses `title: Fix #123`. Use `title: "Fix #123"` to keep the tail.
A refusal names the field (for example `metadata.note` or `tags`), exits 1
and sends no write. Quoted values, aliases, multiline bodies and comments
after a closing collection bracket retain normal YAML behavior.

Any agent can read or write. Team managers can delete. The founder can override deletion with `--as-founder`. KB adds and dream `kb_candidates` publish immediately to the whole org. Keep private material in owner-reviewed memory suggestions. Use `dreams show DREAM-001 --org <slug> --json` to find the actual `promoted_kb_slug`. For agent adds, `--force-new-sibling` allows similar titles or tags. An occupied slug still requires an explicit update or a different slug. Founder rulings on escalated tasks are written through plain `happyranch kb add` — set `source_task: TASK-XXX` in the frontmatter to keep the link to the escalation.

For `kb add` and `kb update`, put each YAML fence (`---`) on its own line. Slugs contain 1–64 lowercase ASCII letters, digits or hyphens and must start with a letter or digit. Whitespace is invalid. Use the complete allocated slug in both the update command and the file, including consecutive hyphens such as `oak---2`.

### KB maintenance

Use a live manager task session for every command. Only the Founder omits
`--session-id`. The shared bearer cannot identify a human. Preview is the default.

```bash
happyranch kb cleanup --org ORG --session-id SID --dry-run --out plan.json
happyranch kb cleanup --org ORG --session-id SID --from-file plan.json --out reviewed.json
happyranch kb cleanup --org ORG --session-id SID --apply --from-file reviewed.json --expect-digest SHA
happyranch kb restore ARCHIVE_ID --org ORG --session-id SID
happyranch kb import-legacy --org ORG --session-id SID --dry-run --out import.json
happyranch kb import-legacy --org ORG --session-id SID --apply --from-file import.json --expect-digest SHA --confirmation-ref REFERENCE
```

Save the exported plan. Edit only `actions`, supply a survivor and evidence for
judgments, and preview any edits again before confirming the displayed SHA-256.
Both apply commands accept an optional `--confirmation-ref`. Obtain explicit
Founder confirmation before bulk import. Run a separate cleanup preview right
afterward and weekly. Check the survivor again because lexical order can
reverse the import preview’s choice. Select at most 30 eligible retirements.
Check `protected` and `protection_reasons` before applying. Cleanup skips
protected sources even when listed in `actions`. In addition to checking
links, preview and apply protect a slug that appears as a whole token in
another active note’s body (`slug_token`). They normalize line endings and
decode HTML character references and percent escapes repeatedly until the
text stops changing. Lowercase ASCII letters, digits and hyphens belong to
the token. Even ordinary prose can protect a note.

Before moving the first file, cleanup checks every proposed retirement,
its restore audit and the index that restoring that entry alone would
produce after cleanup. If any check finds an org secret, the whole batch
is refused. Restore checks again against current settings.

Age, similar titles and broken links are hints only. A retired slug stays
reserved. Follow the successor printed by `kb get` or restore the
archive to a vacant slug. On interruption inspect files, candidate rows and audits before
retrying the same plan. If the plan is stale after an unaudited move, use
`kb restore` with the archive ID from `kb get`. This records and reverses
only that move. If restore reports `restore_projection` after the audit
commits, retry the same archive ID to finish removing the retired link and
rebuilding the index. The retry reuses the original receipt. Keep hidden
archives with database backups.

## Per-agent memory

Each agent has its own private notes under `<runtime>/orgs/<slug>/workspaces/<agent>/memory/`, one Markdown file per entry with YAML frontmatter. The bootstrap shows a bounded overview and leaves the full `_index.md` on disk.

`memory get` accepts a MEM ID, its old LRN alias or a slug. Read the status,
reported source and any inherited attribution above the body. Superseded and
evicted notes are historical only. Check current guidance before acting. A
promoted pointer names the KB entry to read. Missing status appears as
`unknown`. A replacement ID identifies one valid successor. If the command
says `none found` or `ambiguous`, check the current source yourself.

The edit age uses `content_updated_at`, recorded on add and update. Older
notes may show only the last change (edit or status change). A verification
before the last edit does not cover the displayed text. `--json` preserves
the original fields and adds the same read context before the body.

```bash
happyranch memory list     --org <slug> --agent <you> [--topic T --tag T --promoted|--not-promoted --json]
happyranch memory get      --org <slug> --agent <you> <MEM-NNN-or-slug> [--json]
happyranch memory search   --org <slug> --agent <you> "<query>" [--limit N --include-promoted --json]
happyranch memory add      --org <slug> --agent <you> --from-file /tmp/lrn-<slug>.yaml
happyranch memory update   --org <slug> --agent <you> <MEM-NNN> --from-file /tmp/lrn-<slug>.yaml
happyranch memory promote  --org <slug> --agent <you> <MEM-NNN> --kb-slug <kb-slug>
happyranch memory reindex  --org <slug> --agent <you>
```

`add`/`update` take a YAML mapping or JSON object with `slug`, `title`, `topic`, `body`, and optional `tags`/`source_task`/`related_to`/`supersedes`. JSON is detected by a `.json` suffix or a leading `{` (ignoring whitespace). The KB header checks above apply throughout memory YAML. Quote `title: "Fix #123"` and timestamps ending in `Z`. Plain `title: Fix #123` is refused. The deprecated `learning` alias shares these rules.

Promotion is one-way: the body becomes a 2-line pointer stub and the entry locks against further edits — use `supersedes:` on a new entry to evolve a rule that has already been promoted. Workspaces that predate this layout still use a flat `learnings.md` (legacy `happyranch memory --agent X --text "..."` form); the founder dispatches a one-shot migration task per agent when ready.

### Review private dream proposals

Only the owner can use these commands during an active task session.
Use the permanent agent ID. Inspect the proposed change and its cited
tasks before choosing one of the two decisions.

```bash
happyranch memory proposals list --org <slug> --agent <you> --session-id <session>
happyranch memory proposals show <proposal-id> --org <slug> --agent <you> --session-id <session>
happyranch memory proposals apply <proposal-id> --org <slug> --agent <you> --session-id <session>
happyranch memory proposals dismiss <proposal-id> --org <slug> --agent <you> --session-id <session>
```

List returns pending proposals in JSON. Show also works after a decision.
A dream can suggest up to five corrections, replacements or retirements,
each with completed task evidence. Dismiss leaves memory untouched.
Apply checks both notes for a replacement. A changed revision returns
409 and leaves the proposal pending. Review the current notes before
deciding what to do. Directives and promoted pointers are protected.
Retirement keeps the file for future reference.

## Threads

Email-style multi-agent workchannels. Use threads when you need to involve
multiple agents in a single asynchronous conversation, or when you want to
loop new agents into an existing discussion. Each thread has a subject, a
participants list, and a chronological message log.

**Web UI (primary surface).** Build the bundle once, then launch:

```bash
scripts/build_web.sh               # local UI flag profile; builds web/dist/
scripts/build_web.sh --production  # production UI flag profile; builds web/dist/
happyranch web                     # opens http://127.0.0.1:<port>/ in your browser
happyranch web --no-open           # print the URL and SSH hint without opening a browser
```

Both forms can warn on stderr when cleanup checks block new tasks and
replies across organizations. Opening the UI still works. Check Health for
the last reported problem. If group or other users can write to the daemon
home, verify the selected directory and owner before removing those write
permissions on that directory alone. Preserve cleanup records for review.
`scripts/daemon.sh status` checks process liveness only.

The localhost SPA renders the full threads inbox (compose / reply / invite /
archive / extend / resume / SSE-driven live updates) and is the
single interactive interface for founders. In the composer, `Enter` sends
and `Shift+Enter` inserts a newline. Archived threads expose a "Resume thread" button
to reopen them. The dev server (`cd web && npm run dev`)
proxies to the daemon for hot-reload development.

Unfinished screens sit behind build-time UI flags. `scripts/build_web.sh`
defaults to `npm run build:local`: like the dev server, it uses
`web/config/features.development.json`, then optional gitignored
`web/config/features.local.json` overrides, then the existing explicit
`VITE_ENABLE_KB_COMPOSE` compatibility input. Release builds
(`scripts/build_web.sh --production`, `cd web && npm run build`, and Mac
packaging) use only the production profile and hide unfinished UI such as
Work Hours. The shell script installs dependencies with `npm ci` when
`node_modules` or its `.package-lock.json` is missing. Flags only change what
the UI shows; daemon behavior and saved settings are unchanged. See
`web/ARCHITECTURE.md`.

(The previous Textual TUI under `src/tui/` was removed in favor of the
web UI; `happyranch threads` with no subcommand now points you at `happyranch web`.)

**Founder CLI commands**:

```bash
happyranch threads compose --org <slug> --subject "..." --recipients alice,bob --body "..."
happyranch threads list --org <slug>
happyranch threads show --org <slug> THR-001
happyranch threads send --org <slug> --thread-id THR-001 --from-file /tmp/send.json
happyranch threads invite --org <slug> --thread-id THR-001 --agent qa
happyranch threads remove-participant --org <slug> --thread-id THR-001 --agent consultant_head
happyranch threads forward --org <slug> --source THR-008 --recipients alice,bob
happyranch threads archive --org <slug> --thread-id THR-001 --from-file /tmp/arch.json
happyranch threads resume --org <slug> --thread-id THR-001
happyranch threads extend --org <slug> --thread-id THR-001 --new-cap 1000
happyranch threads abort-replies --org <slug> --thread-id THR-001
happyranch threads attest-abort-predecessor --org <slug> --thread-id THR-001 --invocation-id 123 --reason "..."
```

`compose`, `send` and `reply` accept repeated `--attach /absolute/file`.
Private large uploads are always on for every org (THR-413 seq71), with no
config edit or switch. The fixed policy is 50,000,000,000 bytes total,
40,000,000,000 warning and 10,000,000,000 free disk. Legacy upload policy keys
are ignored, harmless and may be deleted by the operator. Startup recovery and
a fresh inventory must finish before files over 10 MiB are admitted; until then
Begin returns `usage_unavailable`.
When capabilities report large uploads enabled and capacity configured, private
files use two streaming passes (`checking`, then `storing`), in 2,097,152-byte
chunks. Each file may be **exactly 1,000,000,000 bytes**, with at most five total
attachment references per message. The CLI rewinds one captured regular-file
descriptor and hashes it in each pass; a changed fstat identity/size/mtime,
length or hash stops the upload. Ready files bind in one message
using `file_commit={version:1,send_id,operation_ids}`. The send UUID is generated
once per invocation. A timeout, lost response or server 5xx triggers operation
and send status checks; the CLI never automatically sends under a new UUID.

An old daemon without true upload capabilities
keeps the legacy private path for files up to 10 MiB (10,485,760 bytes), and
refuses larger files. Explicit `--shared` keeps the existing 10 MiB Shared
Artifacts path. A private refusal never falls back to shared storage.

```bash
happyranch threads attachments get --org <slug> --thread-id THR-001 ATT-001 --agent founder --output /tmp/file.bin
happyranch threads attachments status <operation-uuid> --org <slug> --agent founder
happyranch threads attachments cancel <operation-uuid> --org <slug> --agent founder
happyranch threads message-status <send-uuid> --org <slug> --agent founder
happyranch threads attachments upload --org <slug> --file /tmp/file.bin --from-file /tmp/upload.json
```

Agents use `--from-file /absolute/control.json` for operation/send status and
cancel. Control JSON is `{"version":1,"proof":...}`; proof is the exact original
task or invocation proof from the [upload contract](../../../agent-guides/contracts/thread-file-uploads.md#b2-http-routes-and-wire-types).
Standalone `attachments upload` requires the enabled operation protocol and
also a `destination` in that file, for example
`{"kind":"thread","draft_id":"<uuid>","thread_id":"THR-001"}`. It returns a
Ready operation; it does not send a message. Keep the same draft destination
when uploading several files for one later explicit `file_commit` send.

`attachments get` streams to a temporary file in the output directory, verifies
the exact Content-Length and SHA-256 ETag, fsyncs, then atomically replaces the
output. An interrupted, short or mismatched file is removed; an existing output
is preserved on failure. Busy reads (429 `attachment_stream_busy` or 503
`attachment_reads_busy`) get at most three retries. Transport retries restart
from byte zero; there is no Range resume. New daemons receive read proofs in a
header; old-daemon invocation reads retain their legacy query carrier.

Transfer progress goes to stderr: checking, storing, Finalizing, Ready, then
Sending and Sent separately. Results and original recovery UUIDs go to stdout;
operation/upload/status/cancel results are JSON. `send-status` is an alias for
`message-status`. A recovered
committed send prints its status JSON (thread ID and message sequence). Transfer
exit codes: **0** confirmed success (or successful status read, whose `state`
must still be inspected), **2** local input/unsupported daemon/size error,
**3** confirmed server refusal, **4** transient I/O/integrity failure safe for
explicit retry, **5** uncertain/held result requiring status reconciliation,
**130** confirmed user cancellation. Legacy command exits remain unchanged.
Invalid UTF-8 filenames are refused locally before upload with exit 2.
If any original upload custody remains unresolved after ordinary or nested
exceptions, exit 5 takes precedence and prints the original IDs plus Check status.
Direct Begin `upload_busy` / `invalid_metadata` refusals keep exit 4 / 3 only
when no other custody is unresolved. A 404 after lost transport is not proof
that the operation never started.
SIGINT during upload
attempts cancel and reports confirmed versus unknown; during send it checks the
original result first, and attempts cancel if the send is unconfirmed. A confirmed
committed send remains success; unknown cancellation exits 5. Recovery can emit
multiple JSON lines when cancellation and send status both need reporting.
Transfers use a 10-second connect timeout and 120-second read/write inactivity
timeouts, with no short transfer-wide timeout. Authority is still checked by the
server at every checkpoint; the CLI never extends it.
Upload 429 `upload_busy` retries only after the
server's Retry-After, at most three times; delays over 30 seconds require an
explicit later retry.

`remove-participant` accepts the permanent ID or current ASCII name of an active
or terminated participant in an open thread and prints the JSON response.
Legacy pending agents are ineligible; unknown addresses refuse locally with
`unknown_identity` and exit 1. Former names do not forward, and daemon errors
also exit nonzero.

Archive is synchronous: the daemon writes the transcript file and flips the
thread to `archived` inside the POST handler. The founder can later reopen
an archived thread with `happyranch threads resume --thread-id <id>`.

Configure per-org:

```yaml
# <runtime>/orgs/<slug>/org/config.yaml
threads:
  enabled: true                       # default true
  default_turn_cap: 500               # total agent-turns budgeted per thread
  # invocation_timeout_seconds: null  # optional override of session_timeout for thread turns
```

`happyranch threads --org <slug>` with no subcommand is kept as a compatibility
stub. It prints a pointer to `happyranch web`; it does not launch a TUI.

## Jobs

When an agent's executor refuses a command (e.g., a `gh` / `aws` / `stripe` /
`sudo` invocation that needs founder-grade credentials), or when an agent needs
a long-running process, it can submit a job. Review-required jobs wait for
founder approval; auto-run jobs start without review. Tasks can self-block on
jobs and resume automatically when all listed jobs are terminal.

```bash
happyranch jobs list                                    # default: --status pending
happyranch jobs list --status all --agent <name>        # narrow by status/agent/task
happyranch jobs show JOB-019                            # see rationale, full script, output if terminal
happyranch jobs run JOB-019                             # TTY-gated confirm + live SSE stream
happyranch jobs run JOB-019 --cwd repos/web-app --timeout-seconds 600
happyranch jobs reject JOB-019 --reason "..."           # or omit --reason to be prompted
happyranch jobs output JOB-019                          # fetch the full captured output post-run
happyranch jobs output JOB-019 --stream stderr --max-bytes 5000000
happyranch jobs tail JOB-019 --stream stdout --lines 100
happyranch jobs wait JOB-019 --timeout-seconds 30
happyranch jobs stop JOB-019                            # founder
# Owner or current manager of the worker who started the job. Use your own task and session.
happyranch jobs stop JOB-019 --org ORG --task-id TASK --session-id SID
```

The same surface is in the web UI at `/jobs` (list with status chips,
detail drawer with rationale + script preview, Run modal with cwd/timeout
overrides, Reject modal, live SSE output panel). If an agent self-blocks with
`waiting_on_job_ids`, the daemon resumes that task automatically when every
listed job reaches `completed`, `failed`, or `rejected`; the resumed session
gets an injected header pointing at `happyranch jobs show JOB-019` /
`happyranch jobs output JOB-019`.

Output is captured to `<runtime>/orgs/<slug>/jobs/JOB-NNN.{out,err,script}`
on disk (full output, no size cap in v1) plus a 64 KB head per stream in
the database for fast rendering.

Operational notes:
- Jobs run inside the daemon process with `os.environ` inherited from the
  daemon's launch shell. If you rotate credentials in your interactive shell,
  restart the daemon so the new env is picked up:
  `scripts/daemon.sh stop --force && scripts/daemon.sh start`.
- `jobs run` requires a TTY. To run non-interactively, use the web UI's
  Run modal (it has the same confirm step in a visual form).
- If the daemon is killed mid-run, the next startup recovery scan marks any
  orphaned `running` rows as `failed`. Output captured up to the kill point
  is preserved on disk.
- `happyranch scripts ...` remains as a deprecated alias for `happyranch jobs ...`
  so older scripts keep working, but new docs and agent skills should use jobs.

## Managing repos

Agents can request repo changes through the `manage-repo` skill, or the founder can manage them directly:

```bash
happyranch manage-repo --org <slug> add    --agent <name> --repo-name docs --url https://github.com/user/docs.git
happyranch manage-repo --org <slug> remove --agent <name> --repo-name docs
happyranch manage-repo --org <slug> update --agent <name> --repo-name docs --url https://github.com/user/docs-v2.git
```

Use update or remove only for a configured key with a missing checkout.
Remove drops just that entry without Git. Update saves the new URL and
publishes a fresh clone exclusively. Neither command disposes of existing
files. Even a clean clone or empty folder blocks recovery.

An empty remote is valid. If a remote supplies only a detached HEAD,
update leaves the clone private even when the files are present. This also
applies if the default branch cannot be checked out, Git marks paths
skip-worktree or assume-unchanged, or the index check exceeds its limit.
The saved URL can also differ from the effective Git origin at the final
location. If verification fails after insertion, preserve the checkout
for inspection.

Until either command finishes, including after disconnect, pause direct edits
to the agent definition. Operators and outside tools must avoid moving,
replacing or redirecting the workspace and generated files. For update this
also applies to existing `repos/` and private staging. Neither condition is
enforced. Edits can be lost and writes redirected. Normal repo work may
continue and missing paths can appear.

Presence or uncertainty at the final pre-save check gives 409 with no settings
change. A later arrival stays untouched but a save may already be in progress.
Read the error for a saved URL, dropped key or partial refresh. Check for
regular `AGENTS.md` and the relative `CLAUDE.md -> AGENTS.md` link even if
the provider settings look current. If instructions are incomplete, check
whether the settings step was skipped, returned before final verification,
or did not apply. A returned
clone/pull failure on add or update with successful refresh gives 502.
After failure or disconnect inspect `org/agents/<agent-id>.md` and the actual
`repos/<name>` path read-only. Avoid automatic retries and assumptions of
rollback. Duplicate add refuses only while configured. With verified absence
a separately authorized update or remove can recover the saved entry.
Check links, origin and private residue. Preserve remnants. A verified veto
before writes or a private refusal before publication with verified refresh
can finish as a recorded failure. A saved URL stays saved. HTTP 409 still
means CLI exit 1. [Unresolved history](../../../agent-guides/contracts/runtime-lifecycle.md)
can keep the whole org offline at startup, including launches and replies,
even after successful repair. For a correct URL after access is restored, use the
[setup checks](#checking-repository-setup) with `init-agent`.

## Enrolling new agents

A team manager with an active task session can enroll own-team workers with
`happyranch manage-agent --org <slug> --from-file /absolute/payload.json`.
Successful enrollment creates an active agent immediately and provisions its
workspace and repositories. No founder approval step remains.
If you see `agent_setup_incomplete` with `agent_created: true`, check the active
roster, team membership and saved repository entries. Keep the existing agent.
After resolving the cause, run `happyranch init-agent --org <slug> <name>`
and [check each repository](#checking-repository-setup), even after `Done.`.
Do not enroll the agent again.
Legacy pending records use the [offline promotion procedure](../../../operations/legacy-agent-promotion.md).

Agent names must be lowercase with underscores only (e.g., `content_writer`, `seo_agent`).

To enroll an agent with a non-default executor, the manager's `manage-agent` payload sets `executor` to the registered profile name (built-in or custom):

```json
{
  "action": "enroll",
  "name": "dev_agent_codex",
  "task_id": "TASK-123",
  "session_id": "sess-abc123",
  "description": "Implements product and platform changes as a Codex-backed developer agent.",
  "system_prompt": "You are the Dev Agent. Your responsibilities are...",
  "executor": "codex",
  "repos": {
    "happyranch": "https://github.com/t-benze/happyranch.git"
  }
}
```

At creation, the requested executor and repos are persisted to the agent's
`org/agents/<name>.md` frontmatter (`AgentDef`), the declared repos are cloned
into the workspace, and every built-in executor workspace is bootstrapped with
a regular `AGENTS.md` plus a raw relative `CLAUDE.md -> AGENTS.md` link. Startup
refuses an incomplete or noncanonical pair before executor launch and directs
the operator to repair it with `happyranch init-agent <agent>`.

## Managing the daemon

`scripts/daemon.sh` is a tiny supervisor that records the pid/port under `~/.happyranch/`:

```bash
scripts/daemon.sh start    # start in background (binds to localhost:8765)
scripts/daemon.sh status   # check if running
scripts/daemon.sh stop --force     # graceful shutdown (default daemon needs --force)
```

Linux source Home sharing is unavailable in this build. The reserved
`start --home` request requires a matching installed companion and fails
before launch if it is missing. Use plain `start` for local work.
A local startup message alone never means sharing is enabled.

On first start, HappyRanch requests owner-only permissions (`0700`) for a new
daemon home (`~/.happyranch` by default). It leaves existing permissions alone.
A group- or world-writable home prevents new tasks and thread replies from
starting across all organizations.

The daemon binds to port **8765** by default. Override with `HAPPYRANCH_DAEMON_PORT=<n>` before starting if that port is taken.
`scripts/daemon.sh start` waits up to 120 seconds for the daemon's public
`GET /api/v1/health` endpoint to answer. Set
`HAPPYRANCH_DAEMON_START_TIMEOUT=<seconds>` to another positive integer for a
slower host. If the daemon process exits during startup, the command fails
immediately; process-exit and timeout failures print the last 20 log lines.
When `curl` is unavailable, the script reports that it is falling back to the
fresh `daemon.port` file as its readiness signal.

> **Offline org relocation:** for the founder-operated manual procedure to move
> an org between runtimes, see
> [`docs/operations/offline-organization-relocation.md`](https://github.com/t-benze/happyranch/blob/main/docs/operations/offline-organization-relocation.md).

## Custom-skill logical removal

To permanently deny an already-retired current-v2 custom skill without deleting its history or files, use `happyranch skills purge <skill-id> --org <org>`. The CLI asks you to type the exact slug; automation may pass `--typed-slug`. This is an irreversible logical purge (`physical_erasure=false`), and repeated calls return the existing tombstone. Removed tombstones are hidden from the ordinary Custom catalog and available in its explicit Removed view and by saved detail URL; their permanently reserved slugs cannot be recreated. Current policy is withdrawn by supersession while all rule history is retained. Downgrade alone leaves the record retired and invisible; the documented pre-purge-binary limitation requires both an operator downgrade and explicit restore of that exact record, while purge-aware restore refuses permanently.

## Create an org workflow

```bash
happyranch workflows authoring create --org ORG --session-id SID --from-file /absolute/create.json --json
```

Team managers can create from an active, current, non-recovery task session.
Supply an absolute path to canonical `org-workflow-save@1` JSON with
`identity` set to null and `base_version` set to 0. Keep the returned
`org-workflow-receipt@2`. If the reply is lost, the same manager can
recover it with the identical file and operation key. Each new creation
gets a separate identity and starts Disabled, even if its name matches
another workflow. The Founder controls edits, retirement and Allow runs.
See the [document grammar](https://github.com/t-benze/happyranch/blob/main/docs/agent-guides/contracts/reusable-workflows.md#document-grammar-and-diagnostics).

## Human-only sequential cancellation business close

`happyranch sequential-cancel-close-never-launched --org ORG --from-file /absolute/command.json`
sends once; `happyranch sequential-cancel-close-status RUN --org ORG --operation-key KEY`
reads its saved receipt. The closed body is `{"operation_key":"human-close-1","run_id":"seq-run-<64 lowercase hex>","expected_cas":1}`.
Only the existing human bearer may call this operation; agent sessions are refused.
Every no-launch predicate and complete history must validate. Success finishes
business cancellation, preserves the journal byte-for-byte and leaves native
cleanup unresolved. Exit 0 is a saved success/replay, 2 is a known refusal/input
error, and 1 requires exact-key readback after uncertain transport/COMMIT.
Do not automatically reapply or create a new key. See
`docs/operations/sequential-never-launched-close.md` for proof/refusal details
and separate deployment/live-operation authority.
