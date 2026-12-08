# Isolated Linux .deb launch venue

This recipe addresses the **launch prerequisite** in TASK-20894 B04 for
[large private thread attachments](../../specs/2026-12-04-large-thread-attachments.md).
It follows the [Linux release handbook](../linux-release-handbook.md), using
`dpkg-deb -x`, a private GTK Broadway display and a private D-Bus session. The
installation root is `TMPDIR/linux-deb-*/install/opt/happyranch-desktop`.
It does not install a package with dpkg/apt or invoke maintainer scripts.

The smoke opens the shipping installed `bin/happyranch-app` in its existing
`remote:unsaved` startup state. That state opens Main offline and suppresses
automatic daemon startup. This isolates launch from org setup and the separate
B03 lifecycle venue. No upload is enabled, and no thread, provider or live org
is involved. It is not an installed-system service/menu/polkit qualification.

## Prerequisites and source identity

Use a guarded task worktree at the reviewed integration candidate, not a primary
checkout. Start with a fresh disk-backed task `TMPDIR` and enough space to
extract the existing package and materialize the chosen synthetic fixtures.
Locked Python/npm setup needs the documented dependencies or package caches.

Required tools: Node **24**, npm, uv, git, gzip, sha256sum, dpkg-deb,
`/usr/bin/python3`, broadwayd, dbus-daemon and gdbus.
System Python **3.11 or newer** must import GTK 3, WebKit2 4.1, Secret 1 and Gst
1.0 through GI. The helper uses stdlib `hashlib.file_digest`.
These are system-Python dependencies; bundled CPython runs the CLI/daemon.
The .deb Depends must include `gir1.2-gstreamer-1.0`; inspect the complete field,
not just that one addition. This recipe installs no missing host packages.

B04's **two package attempts are exhausted**. Build **zero** more packages.
Reuse this exact existing package; if it is absent, stop and report:

```text
/home/benze/.happyranch/runtime/orgs/happyranch/workspaces/dev_agent/.happyranch/task-tmp/TASK-20907/b04-final-e0t_844o/deb/happyranch_0.1.0-1_amd64.deb
build source: d69ae9e8c8eccae5ca0798d4a6ebabc16fcb9b4c
SHA-256: 0a284d194b9cbf32b02d2e6fc3359bbc2c303e9bf0d07b9a3d0b75ee1510ea2f
```

The recorded build commit identifies the installed product bytes. A later
QA-only candidate identifies the harness separately; it does **not** turn this
package into final-head product evidence. The launcher records both identities,
checks `build-info.json.source_sha` against `--expected-sha`, and requires a
matching `--expected-deb-sha256` whenever the QA head differs. Do not pass the new
QA commit as the package's build SHA or rebuild to silence an identity refusal.
Any later product change requires a separately authorized package decision.

From the task worktree, these are read-only prerequisites:

```sh
git rev-parse HEAD
git status --porcelain
node --version
command -v uv npm dpkg-deb broadwayd dbus-daemon gdbus
broadwayd --help
```

Do not import GI with the caller's ambient XDG environment. The launcher creates
fresh HOME/config/cache/data paths and sets `GSETTINGS_BACKEND=memory` before
any native app import. No WebKit sandbox-disable flag is used. No Xvfb, Weston,
package installation, physical display or sound device is needed for this smoke.

## Reuse, extract and launch

Run the finite installed smoke inside a HappyRanch job with the genuine current
task/session and a workspace-relative guarded-worktree `cwd_hint`. Keep normal
hooks and the jobs skill's wait/report-completion boundary. The exact commands
inside that job are:

```sh
QA_DEB=/home/benze/.happyranch/runtime/orgs/happyranch/workspaces/dev_agent/.happyranch/task-tmp/TASK-20907/b04-final-e0t_844o/deb/happyranch_0.1.0-1_amd64.deb
test -f "$QA_DEB"
/usr/bin/python3 -I scripts/qa/linux_deb_venue.py \
  --deb "$QA_DEB" \
  --expected-sha d69ae9e8c8eccae5ca0798d4a6ebabc16fcb9b4c \
  --expected-deb-sha256 0a284d194b9cbf32b02d2e6fc3359bbc2c303e9bf0d07b9a3d0b75ee1510ea2f \
  --evidence-dir "$QA_EVIDENCE"
```

`QA_EVIDENCE` is a fresh absolute path under `output/<actual-task>/`. The helper
runs `dpkg-deb -x` into fresh task scratch, checks the digest, recorded build SHA,
and resource manifest with the source packager's trusted `Assets` reader, then
runs the extracted prefix's real launcher. Do not execute its extracted
`/usr/bin` wrapper: that wrapper intentionally points to the system `/opt` install.
No payload/package build, apt/dpkg install or maintainer script is run.

## Smoke evidence and expected output

On success the launch command exits **0** and prints:

```text
SMOKE LAUNCHED: installed GTK owner, visible painted Broadway surface; offline, no daemon
```

`smoke.json` records the package digest/source identity, dependencies, command
exits, private display and GTK application owner PID, plus teardown. The native
state probe is `display-state.json`: at least one non-temporary surface is
visible, has positive dimensions and has received a paint buffer. A small Node
24 WebSocket observer reads the local GTK 3 Broadway protocol directly; it does
not need Chrome, Firefox, a driver or DOM fixtures. The local observer sends
conventional HTTP header casing because this host's Broadway refuses Node's
native WebSocket handshake. It bounds frames to 32 MiB and refuses fragmented,
compressed, masked or unknown server frames/opcodes. `gtk-actions.txt` records
the real installed app's exported GTK actions;
the D-Bus owner must equal the exact app child PID and include `quit`.

This is a **state capture**, not a screenshot or a judgment of what Main renders.
It cannot distinguish correct attachment UI from an error pane. Review the
bounded app log too; report a launch error as a venue failure or observed product
defect, without repairing product code in this slice. A missing capability is
NOT RUN, never PASS. No historical native test or Broadway HTTP-only preflight
substitutes for this installed-app smoke.

TASK-20907's second and final package/launch job `JOB-11311` exited **0** at
build commit `d69ae9e8c8eccae5ca0798d4a6ebabc16fcb9b4c`. Its launch captured a
visible 1152×849 native surface, one paint buffer (11,421 compressed bytes), an
exact installed-child GTK owner, and no daemon markers. Evidence remains in
`dev_agent/output/TASK-20907/installed-smoke-final/{smoke,display-state}.json`
and `final-build-ci-receipt.json`. Earlier `JOB-11308` is historical only.

**Product observation, not repaired here:** the installed app required SIGKILL
after the helper's ten-second TERM grace; Broadway exited -6. The recorded owned
groups were quiet and the private socket directory was removed. This is not
successful product Quit/drain evidence. The retry does not spend another package
or Mac run to reproduce an already recorded observation.

## Mixed-load H/C campaign

The manager narrowed B04 to the following producer for Q25's H/C legs and Q24's
OS-signal observation. `scripts/qa/mixed_load_campaign.py` calls the merged
[B03 synthetic venue CLI](isolated-runtime-copy.md) for init, launch, exercise,
census, stop and teardown; it does not import/modify B03 or add a product hook.
It operates on **one fresh synthetic alpha runtime**. It never adopts a live or
caller-supplied runtime and enables uploads only through B03's synthetic config.

Use the locked project Python, Linux `/proc`, disk-backed task TMPDIR, more than
the synthetic 10 GB free-disk floor, and enough scratch/RAM for the selected file
size. No provider credentials, real org secrets or ambient HOME/XDG/bearer are
inherited. The fixed B03 local executor can run; it contacts no model/provider.
Prepare the supported environment once, in the task worktree:

```sh
UV_PROJECT_ENVIRONMENT="$TMPDIR/b04-env" uv sync --frozen --no-dev --python 3.13
```

The small launch qualification is this **job script**, not a product oracle:

```sh
set -eu
"$TMPDIR/b04-env/bin/python" --version
"$TMPDIR/b04-env/bin/python" scripts/qa/mixed_load_campaign.py \
  --evidence-dir "$QA_EVIDENCE" --bytes 10485760 --legacy-bytes 1048576 \
  --cycles 1 --cadence-ms 100 --upload-rate 10485760 \
  --download-rate 10485760 --signal SIGINT
```

Submit using `happyranch jobs submit --org happyranch --from-file ABSOLUTE_JSON`
with the actual task/session, `interpreter: "bash"`, the worktree `cwd_hint`,
`review_required:false` and a bounded runtime. For a longer campaign, use
`persistent:true` and the durable blocked-job boundary. A short false-mode smoke
may use `happyranch jobs wait JOB-NNN --org happyranch --timeout-seconds 30` as
allowed by the jobs skill. Inspect the actual terminal receipt and exit code;
admission alone is not smoke evidence. Expected finite output includes
`LOAD_WINDOW_OPEN`, `LOAD_WINDOW_CLOSED`, and `CAMPAIGN_RECORDED .../receipt.json.gz`.
Exit 0 means the harness recorded its run and B03 shut down/teardown succeeded,
never that a product oracle passed. Any refused load/CLI exit remains in the raw
receipt and must be assessed independently by QA.

For a later authorized long observation, change the same driver arguments to,
for example, `--bytes 10485760 --legacy-bytes 1048576 --cycles 30
--upload-rate 2097152 --download-rate 1048576 --signal SIGTERM`. These are
producers, not instructions to execute a full acceptance campaign in this task.
`--signal none` leaves both upload clients uninterrupted. N cycles repeat H/C
load; they do not exercise Q28's UI play/seek/open/close cycles. Both SIGINT and
SIGTERM are supported as separate invocations, never simulated exceptions.
Select a 1 GB size sweep separately with a fitting cycle count. Bound seed/scan
files remain charged between cycles: B03 has a 20 GB total storage limit. The
driver never raises that limit or deletes committed attachments to hide capacity
refusals. Before each cycle after the first, the driver polls the previous
scan's existing original-operation status, at least one second apart, for at
most 180 seconds (or the shorter cycle timeout). Status 200 with non-null
capacity means the existing inventory gate was available at that instant.
Null capacity waits for the normal lifecycle refresh; a refused/unreadable
status or deadline stops with retained diagnostics. The first cycle uses B03's
initial readiness. This neither reserves capacity nor guarantees the next Begin;
any actual setup failure still stops with its partial receipt, without replay.

B08's retained cycle-6 Begin returned `503 usage_unavailable`; the private B03
observer recorded an incomplete inventory in capacity preflight, before snapshot,
durable operation or reservation allocation. This is a conformant admission
closure under the spec's capacity contract. Cleanup can invalidate an inventory
that observed a released inode, and the normal lifecycle refresh has a minute
backoff. The driver waits for that refresh using the existing receipt/status
route, without refreshing inventory itself or inferring non-admission from a
404 or absent census row. Each cycle receipt records the original probe ID,
poll timestamps and observed availability.

Each cycle prepares a Ready operation for a send scan, starts **two actual CLI
upload subprocesses**, and waits for a paced chunk request. The one-body/org
admission may refuse the other client with `429 upload_busy`; its actual
Retry-After, CLI exit and original-operation cleanup remain observations. Then it
runs the legacy **five-file multipart compose**, **four slow authenticated
private downloads**, and a JSON file-commit **send scan** concurrently against
that same daemon. Fixtures are physically written and hashed, not sparse-size
claims. The seed file is sent through the real CLI before measurement load so
all four downloads read a real bound private attachment. The scan uses its own
Ready operation and original send ID, not a replay of the seed.

A bounded loopback proxy observes all standalone uploads, including the unpaced
scan setup, and forwards their bearer/proof unchanged to
the B03 daemon and paces each 64 KiB body segment. Only its private client daemon
locator points at the proxy; B03's actual daemon markers stay unchanged. The
proxy adds no server buffer/counter hook. After `--signal-delay-ms`, the signal
leg polls every 5 ms for up to `--signal-timeout` seconds (default 20, maximum
60), joining a partial paced request to either client's unique draft, its still
running retained `Popen`, and B03's existing `upload_body_admitted`/leaving events.
It signals the admitted client even when the other client was refused. The
receipt records PID, operation ID, admission event, timestamp, phase/path, forwarded
versus declared bytes, actual CLI exit, original IDs, census and cancel results.
It also reads the original operation's status after the signaled client exits,
before driver cleanup. Forwarded bytes do not establish server-consumed bytes;
the admission and partial-request observations can race retirement. If no
eligible request appears by the deadline, the signal is explicitly NOT RUN and
the campaign exits nonzero. This
qualifies neither every Q24 phase nor successful SIGTERM cancellation semantics.
Record the actual exit even when it differs from the expected signal exit:
SIGINT can return 5 if the CLI receives `202 cancelling` before the original
body retires. A later `cancelled` status does not rewrite that earlier unknown
result into exit 130. Keep both the cancel response and post-signal readback.

`window.json` is an atomically updated open/closed locator, with runtime path,
loopback URL and UTC/monotonic open time. Watch it from the QA task; while open,
manually run the existing browser harness and installed-.deb native legs using
their supported connection/auth steps for **this synthetic runtime**. Bind those
separate receipts to this window/cycle and their actual source/package IDs. Do
not print/copy the private token into output, command lines or a thread. Adjust
rates/size to provide enough real overlap; the window closes when loads retire,
with no idle tail presented as load. There is no scripted native interaction or
new browser runner here, and the offline installed-launch smoke alone does not
connect the app or qualify attachment UI.

`receipt.json.gz` is a streamed JSON document containing **raw_samples** and
**campaign** metadata; `summary.json` is the small terminal index, linking the
per-cycle `cycle-N-receipt.json` records including signal and CLI/status evidence.
The sampler
uses a fixed target cadence (100 ms by default), with actual and scheduled
monotonic times so overruns remain visible. It records the driver's full Linux
process tree, PID/PPID/start ticks, RSS, available PSS/fds, the real daemon PID
through B03's events, and client PIDs. The sum includes harness/proxy/client
memory: QA must distinguish that from the daemon subtree and explain allocator,
framework/socket and page-cache overhead. Slow readers hash/count/discard bytes;
they never buffer a complete download in the harness.

The receipt links `proxy-requests.jsonl.gz`, which streams each paced request's
timestamps, forwarded bytes, HTTP status/state/code and transport-error class,
without headers or bodies. Per-cycle before/after censuses stream to `cycle-N-census.json.gz` to avoid accumulating them in RAM.
This distinguishes server refusals from proxy/client closure observations.

Server-exposed `/health` host-session admission and operation status/check/store/
capacity values are sampled. **Capacity/reservation is not live memory.** The
optional `attachment_allocations` health field exports current/peak Python-owned
attachment payload bytes by fixed domain and aggregate. The sampler writes its
`current_bytes` to `attachment_live_bytes`, retains the complete block, and keeps
null if the field is absent. See the [accounting boundary](../../agent-guides/contracts/thread-file-uploads.md#attachment-allocation-diagnostic).
Compare with the daemon's RSS/PSS and warmed idle baseline at matching timestamps;
the full driver process-tree sum also includes harness/proxy/client memory.
Framework/parser/ASGI queues, kernel sockets, native/SQLite internals, allocator
and Python-object overhead and page cache are excluded from the gauge and need
separate measurements/explanation. The aggregate peak lasts until process exit;
compare campaign before/after peaks and current recovery, allowing sampling skew.
B03 census before/after original-ID cleanup and after graceful stop records
custody/file observations. Missing counters/errors remain explicit. The gauge
alone does not qualify spec memory-budget rows/T25; unexplained excluded memory
keeps large admission off in live orgs.

On a campaign failure, `diagnostics-failure/index.json` is copied into the
evidence directory before client termination or runtime removal. Every run
also captures `diagnostics-before-stop/index.json` and
`diagnostics-after-stop/index.json` before B03 teardown. These retain sanitized
daemon/event and CLI stdout/stderr head/tail excerpts (at most 256 KiB per
stream), full byte counts/SHA-256 digests, a gzip census, explicit POST status
readbacks for known original operations, and recent/active proxy rows. The
complete header/body-free proxy history stays in `proxy-requests.jsonl.gz`;
the diagnostic index links it and declares the 1024-row recent-history bound.
No bearer/proof headers, control bodies, DB or config are copied. Failed status
reads and missing census rows never establish non-admission. Capture failure
preserves scratch and prevents runtime deletion. `streams/` contains final
bounded CLI/B03/supervisor excerpts; files exceeding 1 MB use gzip.

## Unqualified producers and acceptance

Installed-native scripted interaction, power loss, 100k inventory, maximal
secret sets and uncertain COMMIT/CAS producers are **OUT OF SCOPE / NOT RUN**
where no supported producer exists, following plan row 6 and the manager's
narrowing. Q28's 30 play/seek/open/close plus 30 interrupted UI cycles, browser/
native retained URLs/workers/handles/focus/locale measurements, second-org mixed
load, connector/video load, scale sweeps, inactivity and every phase-specific
signal/fault oracle remain separate QA work. This driver is launch qualification
for the narrowed H/C producer, not a complete Q24/Q25/Q28 or budget verdict.

No Mac build/run is used; both reserved final Mac runs remain untouched. Safari,
screen-reader speech, physical sound/HiDPI/pointer, live tailnet and reference
4-core/8-GB timing remain unavailable or separately unqualified. Large admission
remains off in every live org. Product defects observed during qualification are
reported with their evidence, never repaired in this slice.

## Teardown

The campaign owns all client `Popen` handles, waits for workers, stops/joins its
pacing proxy and sampler, and asks B03's retained supervisor to stop normally.
It records the supervisor exit and final census, then uses B03's guarded teardown
CLI and removes its own short socket directory. Only after successful teardown
and observed client retirement does it remove its fresh campaign scratch.
A nonzero/unknown stop preserves scratch and records the uncertainty; job Stop
or timeout is never graceful shutdown evidence. Inspect `summary.json` and the
compressed receipt before proceeding. No live PID or lifetime lock is modified.

The installed-launch helper gives only its own fresh process groups TERM, waits up to ten
seconds per group and records any KILL fallback. It reaps the direct children and
checks `/proc` for remaining non-zombie members with both the owned PGID and SID.
This is harness cleanup, not a product Quit/drain/OS-signal acceptance assertion.
Escaped/daemonized descendants are not fully contained by process groups; retain
uncertainty if observed. It never invokes `systemctl stop`, touches a daemon
lock, or signals a PID obtained from another runtime's markers.

Only the fresh short `/tmp/hr-<task>-*` directory holds sockets (mode 0700); it is
removed after the owned groups are observed quiet. Failures retain task scratch
and record its exact path. Builds, extracted prefix, temporary homes and full
streams remain under task `TMPDIR`. Output keeps bounded log excerpts plus total
lengths/digests and the small state/receipt files. Inspect those receipts before
removing the exact task-owned scratch; do not delete another task's venue or
recursively remove the task TMPDIR while a job is running.

Required publication checks remain `scripts/local_ci.sh all` via a durable job,
`git diff --check`, exact-head hosted **Source Boundary Lint** and **Web Lint
(Node 24)**, independent review and independent QA. No retired Vitest/Python unit
suite, general integration, ad hoc Product E2E, service restart or live enablement
is authorized by this recipe.
