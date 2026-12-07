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
checkout. Start with a fresh disk-backed task `TMPDIR` and enough space for the
handbook's private CPython, Go and npm builds. The build downloads its own pinned
CPython 3.12.10, runtime wheels, npm dependencies and Go dependencies. Network
availability and package registry health are separate prerequisites.

Required tools: Node **24**, npm, uv, native Linux Go/C toolchain, git, tar, gzip,
sha256sum, readelf, dpkg-deb, `/usr/bin/python3`, broadwayd, dbus-daemon and gdbus.
System Python **3.11 or newer** must import GTK 3, WebKit2 4.1, Secret 1 and Gst
1.0 through GI. The helper uses stdlib `hashlib.file_digest`.
These are system-Python dependencies; bundled CPython runs the CLI/daemon.
The .deb Depends must include `gir1.2-gstreamer-1.0`; inspect the complete field,
not just that one addition. This recipe installs no missing host packages.

TASK-20907's first build used
`bb09ea71148797bb703ef766f34dcd07458603ee`. The integration source was then
re-fetched and fast-forwarded to `2d91b79a0f4c65001967139f2b3113d77e08dd4b`
(the sibling's crash-fixture registration fix only). This recipe and its helpers
are committed above that source. A new final candidate needs its own
source-authenticated package; an old package is not final-head evidence.
The builder exports **committed HEAD**, so commit all intended product inputs first.
Record `git rev-parse HEAD` and the package's `build-info.json.source_sha`.

From the task worktree, these are read-only prerequisites:

```sh
git rev-parse HEAD
git status --porcelain
node --version
go version
command -v uv npm gcc readelf dpkg-deb broadwayd dbus-daemon gdbus
broadwayd --help
```

Do not import GI with the caller's ambient XDG environment. The launcher creates
fresh HOME/config/cache/data paths and sets `GSETTINGS_BACKEND=memory` before
any native app import. No WebKit sandbox-disable flag is used. No Xvfb, Weston,
package installation, physical display or sound device is needed for this smoke.

## Build, extract and launch

The package-build allowance for this entire B04 slice is **two attempts total**,
including failed attempts and continuations. Do not reset it on a new task.
Keep each attempt marker and build receipt in the original task output. There
is no automatic retry. The payload and .deb are scratch, not committed binaries.

Submit the supported commands below as a durable HappyRanch job with the genuine
current task/session, `review_required:false`, `persistent:true`, a workspace-
relative worktree `cwd_hint`, and a bounded runtime. Before submission, write an
attempt marker with the exact HEAD to the task output and check the remaining
allowance. In a noninteractive turn report the real job in flight; inspect its
authenticated terminal receipt in the continuation before claiming success.

Inside the job, use a fresh task-owned build HOME and an allowlisted child
environment (`PATH`, task `TMPDIR`/`TMP`/`TEMP`, `LANG=C.UTF-8` and that HOME).
Do not inherit runtime session settings, org secrets, Python/uv overrides or the
founder's XDG/DBus/display settings. Do not change the parent shell's HOME.

Set `QA_EVIDENCE` to a fresh absolute directory under
`output/<actual-task-id>/`. After checking/writing the attempt marker, these are
the exact Bash commands inside that durable job (the child gets a fresh HOME):

```sh
QA_BUILD=$(mktemp -d "$TMPDIR/b04-build.XXXXXX")
mkdir -m 700 "$QA_BUILD/home"
env -i PATH="$PATH" HOME="$QA_BUILD/home" TMPDIR="$TMPDIR" \
  TMP="$TMPDIR" TEMP="$TMPDIR" LANG=C.UTF-8 \
  bash -eu -s -- "$QA_BUILD" "$QA_EVIDENCE" <<'B04'
QA_BUILD=$1
QA_EVIDENCE=$2
QA_SOURCE=$(git rev-parse HEAD)
git diff --exit-code
git diff --cached --exit-code
bash packaging/linux/build-payload.sh --dist-dir "$QA_BUILD/payload"
payloads=("$QA_BUILD"/payload/*.tar.gz)
test "${#payloads[@]}" -eq 1 && test -f "${payloads[0]}"
bash packaging/linux/build-deb.sh "${payloads[0]}" --dist-dir "$QA_BUILD/deb"
packages=("$QA_BUILD"/deb/*.deb)
test "${#packages[@]}" -eq 1 && test -f "${packages[0]}"
sha256sum "${packages[0]}"
dpkg-deb -f "${packages[0]}" Depends
/usr/bin/python3 -I scripts/qa/linux_deb_venue.py \
  --deb "${packages[0]}" --expected-sha "$QA_SOURCE" \
  --evidence-dir "$QA_EVIDENCE"
test "$(git rev-parse HEAD)" = "$QA_SOURCE"
git diff --exit-code
git diff --cached --exit-code
B04
```

Select the **single** resulting `.deb` (fail if zero or multiple), retain its
SHA-256 and `dpkg-deb -f PACKAGE Depends`, and launch it using:

```sh
/usr/bin/python3 -I scripts/qa/linux_deb_venue.py --deb "$QA_DEB" --expected-sha "$(git rev-parse HEAD)" --evidence-dir "$QA_EVIDENCE"
```

`QA_DEB` is the absolute path of that single package. The launcher runs
`dpkg-deb -x` into fresh task scratch, validates the source SHA and the main
resource manifest with the source packager's trusted `Assets` reader, then runs
the extracted prefix's real launcher. Do not execute its extracted `/usr/bin`
wrapper: that wrapper intentionally points to the system-wide `/opt` install.

The reproducible job submission payload for the current task is retained as
`output/TASK-20907/venue-job.json`; its script records exact argv, tool versions,
source SHA, build attempt, package SHA-256 and per-command exit codes. Use the
current session proof when deliberately submitting a continuation; never replay
an uncertain submission or substitute a predecessor session.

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

TASK-20907's first build/launch job `JOB-11308` completed with exit **0**; payload,
Debian packaging and installed-launch commands each exited **0**. Build count
was **1/2** at that checkpoint. The package's SHA-256 was
`1cd5b06616c6ca50958254e1aeb9ab4c49c903e435e4d3ba25b8805d33d64fd6`.
The captured native surface was visible, 1152×849, with one paint buffer
(11,421 compressed bytes); the GTK bus owner was the exact app child. No daemon
marker was created. This receipt belongs to the earlier `bb09ea71` source;
the task completion must name the second build's actual source/digest and job
receipt before treating the refreshed candidate as launched.

Evidence: `output/TASK-20907/build-smoke-receipt.json`,
`installed-smoke/smoke.json`, `installed-smoke/display-state.json` and
`installed-smoke/gtk-actions.txt` in the task workspace. Full package/install
paths are in those receipts, under task TMPDIR. App logs contained GLib
deprecation warnings and a Broadway hardware-acceleration warning. The app did
not exit within the helper's ten-second TERM grace and required KILL; Broadway
exited -6 during teardown. All four owned process groups had no remaining
non-zombie members, and the private socket directory was removed. These are
launch/cleanup observations, not successful product Quit or drain evidence.

## Later campaign readiness and limits

The combined plan explicitly requires these additional campaigns. **None is run
by this smoke, and this launch helper is not their scenario driver.**

| Plan cells | Required later producer/observer |
| --- | --- |
| Q25 | Two real upload clients, legacy five-file multipart, four slow downloads and send scan concurrently, both disposable orgs, native video and connector; size sweep 1 B/10 MiB/100 MB/1 GB; 100 ms whole-tree RSS/PSS plus application live-byte/queue counters and explained overhead. |
| Q28 | 30 play/seek/open/close cycles plus 30 interrupted cycles, locale/reduced motion, focus/caret, real retained requests/URLs/workers/handles and interaction timing. Repeated app launches do not exercise these cycles. |
| Q08/Q10/Q15/Q17/Q20/Q21/Q24/Q30 | Named source mutation, stream/identity/COMMIT/response-loss, cancel/revoke and fault producers; actual OS SIGINT during CLI check/store/finalize and send uncertainty, retaining original IDs and DB/custody census. Raising KeyboardInterrupt is not OS-signal proof. |
| Q12/Q17/Q26 | Mixed-writer/accounting races, client 50-record journal bound, hostile/oversized preview fixtures and independent consumed-byte/node/pixel counters. |

The plan's existing owner scripts are separate finite checks; running them in
parallel against independent runtimes does not create the Q25 shared-load venue.
Native source test passes likewise do not qualify installed composers, player,
Save/dialog ownership, target switching or connector behavior. A campaign driver
still needs supported shared disposable-org/auth fixtures, native interaction
and fault producers, and the corresponding counters. Those producer bindings
are not supplied by this launch-only recipe. Hand that gap back explicitly;
do not invent expected results or turn a command scheduler into product coverage.

No Mac build/run is used; both reserved final Mac runs remain untouched. Safari,
screen-reader speech, physical sound/HiDPI/pointer, live tailnet and reference
4-core/8-GB timing remain unavailable or separately unqualified. A headless
Broadway state probe cannot close those cells. Large admission remains off in
every live org.

## Teardown

The finite helper gives only its own fresh process groups TERM, waits up to ten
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
