# Manual Mac native probe

`happyranch-mac-native-probe` is the **one** new job authorized by Founder
THR-346 msg6 (root TASK-15047, S0 TASK-15050). It observes Darwin prerequisites
for the frozen Mac app. S0 does not build the app, run a daemon, fix runtime
code, install tools, or change the host. The later explicitly authorized
connector-launchd suite below permits its bounded stand-in LaunchAgent lifecycle.

The job already exists. Founder THR-346 msg20 authorizes updating that **same**
job only from a reviewed and merged `config.xml.in`. The engineering manager or
founder applies the merged file through the existing job's configuration API;
this PR does not update the live job. Never create or copy another job, and do
not trigger a build under this repair's authority. Record the merged source SHA
and configuration SHA256 with the update receipt. This is a
Freestyle job with NullSCM: neither controller Git nor the Git SCM plugin is
used. The existing `mac-mini` label and build-timeout plugin must be available;
do not install or reconfigure them on this authorization.

The authorized controller API origin is `http://127.0.0.1:8081`; use
`curl --netrc-file /home/benze/.config/jenkins/netrc` with the bounded curl
wrapper in KB `jenkins-job-setup-and-durable-observation`. The browser-only
address is `http://192.168.18.174:8081`. Use only this credential-file reference;
never read, print, copy or embed its contents or other
credentials in the template, source checkout, parameters or archived evidence.
Missing credentials block configuration updates/submission. No controller
executors, sudo, credential configuration, daemon deployment or restart is needed.

Submit manually with:

- `SOURCE_SHA`: required 40-hex commit. The shell validates it, initializes a
  fresh empty checkout, fetches **only that SHA** with `--depth 1 --no-tags`,
  checks out detached, and checks `HEAD` against the requested SHA. Global Git
  configuration and credential helpers are disabled for this public fetch.
- `SUITE`: defaults to `truth`. The shell accepts only a bounded identifier;
  the pinned Python dispatcher's argparse allowlist validates the actual suite
  before spawning anything. This is deliberately a string parameter so future
  reviewed slice PRs can extend the dispatcher without editing the Jenkins job.

There are no SCM/cron/remote-token/upstream/downstream triggers, concurrent
builds, controller checkout or credential bindings. The absolute build timeout
is 90 minutes after the reviewed template is applied. The EXIT trap removes only the build's fresh checkout scratch;
`evidence/` stays for archival. Catchable cancellation runs cleanup; SIGKILL,
agent loss or machine failure may leave scratch and must be reported honestly.
The next run does not sweep previous scratch. Jenkins retains 20 builds/30 days.

## Output bounds and failure handling

### Packaging toolchain preflight (THR-346 msg86 Option B / TASK-15955)

`SUITE=toolchain` provisions uv **0.12.21**, Node **24.19.0 LTS** (bundled npm),
and Go **1.23.12** from official Darwin arm64 release tarballs. The exact URLs,
SHA256 and official checksum sources are reviewed at `SOURCE_SHA` in
[`toolchain-pins.json`](../../../scripts/mac_native/toolchain-pins.json).
The source-side provisioner downloads directly with curl (10s connect, at most
90s/artifact across its origins, 128MiB per combined archive, with the resume
offset subtracted from curl's transfer cap) inside one 240s provisioning
budget. Each attempt uses the remaining artifact/provisioning time, reserving
at most 5s per later origin and at most 20% of that remaining time for fallback
(Go's first attempt: about 80s). Unspent time stays available to later origins.
The process deadline allows up to 1s to collect curl's final metrics,
clipped by the original artifact/provisioning deadlines. There are no curl
retries, ambient proxies, curl config or credentials. It verifies SHA256 **before** opening each
archive; a mismatch refuses extraction. Safe tar extraction also limits members
(20,000 per archive, 30,000 aggregate), each file (256MiB) and total payload (768MiB). Partial trees are never
reused; the existing job EXIT trap deletes them with its private scratch.

Origins are attempted in pins-file order, once each. Every origin uses the same
artifact SHA256; curl [resumes](https://curl.se/docs/manpage.html#-C) the same
partial file across these listed origins for that exact pinned artifact.
There is no cross-artifact or cross-run reuse. A checksum mismatch deletes the
file and stops immediately, without trying to hide it through fallback.

| Artifact | Ordered official origins | Official source |
| --- | --- | --- |
| Go 1.23.12 Darwin arm64 | `go.dev/dl/`, `dl.google.com/go/`, `golang.google.cn/dl/` | [Go downloads](https://go.dev/dl/), [Go's download handler redirects to dl.google.com](https://github.com/golang/website/blob/master/internal/dl/server.go), [Go's server registers the China site/download handlers](https://github.com/golang/website/blob/master/cmd/golangorg/server.go) |
| Node 24.19.0 Darwin arm64 | `nodejs.org/dist/v24.19.0/` | [Official release directory](https://nodejs.org/dist/v24.19.0/) |
| uv 0.12.21 Darwin arm64 | `github.com/astral-sh/uv/releases/download/0.12.21/` | [Astral release](https://github.com/astral-sh/uv/releases/tag/0.12.21) |

The Go front ends can redirect to the same Google download host; these origins
do not promise independent connectivity. No third-party mirrors are allowed.
`provisioning.attempts` survives failure and records artifact/origin, actual curl
exit (including signal termination), bounded stderr tail (2048 bytes), all ten
`-w` metrics, and whether the hash passed. Metrics are `http_code`, `url_effective`,
`num_redirects`, `remote_ip`, `time_namelookup`, `time_connect`, `time_appconnect`,
`time_starttransfer`, `time_total`, `size_download`. Unavailable metrics are null.
Each attempt also records `resume_from_bytes`, `archive_bytes`, `bytes_received`
(nonnegative file growth during this attempt) and `elapsed_seconds` from the
local monotonic clock. These independent observations remain available after a
deadline kill where file metadata is readable; they do not invent curl metrics.
Already available complete metric lines are retained even after a partial
write-out; kill-time pipe draining is nonblocking and capped at 64KiB per pipe.
Only numeric metrics and validated IPs survive; effective URLs omit userinfo,
query, fragment and unrecognized paths, including signed GitHub asset paths.
Only recognized curl network-error lines survive in stderr; arbitrary messages
retain their curl code with detail omitted. Headers/cookies, account identifiers,
credentials and raw authentication output are never reported. Curl's stdout is
retained up to 8192 bytes and stderr as a rolling 2048-byte tail while draining;
there are at most five attempts. No verbose/header dump is enabled.

Before provisioning, a separate non-gating 30s observation records the effective
user/uid and whether `claude`/`codex` resolve on the fixed host PATH, a parsed
`--version`, and exit-only [Claude `auth status`](https://code.claude.com/docs/en/cli-reference)
or [Codex `login status`](https://developers.openai.com/codex/cli/reference/).
The existing 5s/command and 1024-byte cap apply. The existing job's isolated HOME
is preserved: host-stored login is **unverified**, and no credential file is
inspected/copied or session started. Exit 0 means credentials present/session
untested; exit 1 means unauthenticated or status failed; unsupported/failed/timed
out commands stay unavailable. This evidence remains in `executor_feasibility`
even if the first download fails; it does not gate `ready` or prove a real session.

Only this suite's child processes receive the three scratch bin directories
prepended to the fixed job host PATH. No host PATH file, ~/.local, Homebrew,
host cache or persistent tool installation is changed. uv/npm/Go caches are
under the private toolchain directory, including GOROOT/GOPATH/GOMODCACHE/GOCACHE.
`GOTOOLCHAIN=local` prevents automatic Go downloads; GOFLAGS is inherited unchanged. Existing job HOME/temp/user-site isolation
and locked Python-library bootstrap remain unchanged. Other suites do not fetch
these tools, except `packaged`, which explicitly reuses the returned process
environment for its separately authorized app build and frozen observations.

The packaging wrapper already isolates npm/Go/Swift/uv caches under output
scratch. Its freezer overrides `UV_PYTHON_INSTALL_DIR` with its reserved
freeze-work/python-install, requests exactly `cpython@3.12.10` with `--no-bin`,
then disables Python downloads. Before frozen `uv sync --group build --frozen`,
the fresh project venv receives the complete wheel-only backend closure from
[`packaging/build-backend-requirements.txt`](../../../packaging/build-backend-requirements.txt)
using `uv pip install --require-hashes --only-binary :all:`. The sync uses
`--no-build-isolation-package happyranch`, so the editable root cannot resolve
an unpinned backend. Other packages retain build isolation; runtime manifests and
uv.lock are unchanged. Both a mismatched hash and an omitted transitive pin
refuse under uv 0.12.21; see the PR evidence.
The pinned uv release embeds that Python artifact's SHA256
`2579c9ffcbb0a745f1de3d645612c7466269eb9a23316a54ece49d50c1c9122f`
([versioned catalog](https://github.com/astral-sh/uv/blob/0.12.21/crates/uv-python/download-metadata.json)).
Node dependencies use `npm ci` and the committed package-lock integrity pins;
Go uses `-mod=readonly`/go.sum with `GOTOOLCHAIN=local`. No packaging command is
run by this preflight. Native build compatibility is still unproven.

After provisioning, all seven tools are observed: command path/version/file and
native arm64/arm64e or universal architecture (npm uses its bundled Node).
uv, Node and Go must match the exact pins and scratch executable paths; npm
must also resolve from the provisioned Node tree. Swift>=6, Xcode>=16, regular job Python 3.14
and packaging utilities must be present. Go must be exactly the provisioned 1.23.12 Darwin/arm64. This preserves the
[build contract](../../../app/mac/README.md#internal-candidate-build)
conservative 1.23 line for the pinned gVisor runtime internals. Host Go 1.26.1
is not used; newer maintained compatibility remains unestablished. No Go module
or runtime dependency update is included.
`ready` stays false on missing, incompatible, failed or truncated observations.
The observation phase has one 90s deadline, five seconds/command and 1024 output
bytes/command. Scratch free bytes are recorded. No app build/run occurs.

**Native proof:** build 19 at d9ff2f85 reached the first Go download after the
locked bootstrap, then failed with curl 28 and no transfer diagnostics. It proves
neither toolchain readiness nor a packaged app. A separately authorized exact-head
source probe subsequently established readiness in build23 at PR1485 head
`5b66b30`: uv0.12.21, Node24.19.0/npm, Go1.23.12, Swift6.3.2, Xcode26.5 and
Python3. Packaged execution, signing and host login remain unverified. Verify
live job limits and exact-SHA fetch capability read-only before any submission.
If no official origin for an artifact is reachable without a proxy, host/job
change or new credential, stop and report to the founder; do not work around it.
No app-build or packaged-run allowance is spent here.

Portable checks, outside the retired Python unit suite:

```sh
python3 -B -m unittest scripts.mac_native.test_toolchain scripts.mac_native.test_provisioning -v
```

### Existing job bounds

`build.log` and `probe.log` each retain at most 4 MiB (4,194,304 bytes). A pipe
reader writes only that many bytes and checks one extra byte: exceeding the
cap fails the build nonzero and closes the pipe. This also bounds checkout
command output without imposing a file-size limit on Git's fetched packfiles.
The dependency bootstrap and Python probe share `ulimit -f 262144`: each regular
file, including `probe.json`, is limited to 256 MiB (268,435,456 bytes). This job
runs `#!/bin/bash -p`, not POSIX mode, so `-f` uses 1024-byte units. Apple's
[Bash 3.2 implementation](https://github.com/apple-oss-distributions/bash/blob/main/bash-3.2/builtins/ulimit.def)
sets the file-size block factor to 1024; a local Bash 5.3.9 `ulimit -f 1`
probe reported `RLIMIT_FSIZE=(1024,1024)`. Native confirmation remains separate.
A file-size-limit signal or write error fails nonzero. The 4 MiB log pipe caps
remain independent of this per-file allowance.

`identity.txt` is capped at 64 KiB (65,536 bytes), including cleanup. Its producer
uses the same pipe reader with a 65,514-byte cap, reserving 22 bytes for the
longest `scratch_removed` receipt. Identity overflow or a write error fails
nonzero. The receipt append is checked; a failed append cannot claim success.

The parent shell owns scratch and runs cleanup after the capture pipeline ends.
It saves the original stdout/stderr before capture and copies only the first
1 MiB (1,048,576 bytes) of `build.log` to the saved console descriptor, followed
by a truncation marker when needed. All console output, including cleanup and
saved-descriptor diagnostics, passes through one additional 1 MiB cap plus a
fixed truncation marker. Excess console input is drained without retaining it,
so overflow cannot interrupt cleanup with SIGPIPE. The parent waits for this
reader and checks its status. Cleanup never writes the log back into itself.
The reader is an ordinary child connected through `mkfifo`'s private
`evidence/.console-pipe`, compatible with Bash 3.2; cleanup checks its unlink.
Bootstrap errors before this reader starts suppress diagnostics and exit nonzero.
Log, identity or console overflow fails nonzero. Cleanup attempts to append
`scratch_removed=true` or `false`, including for an early platform/parameter
failure; a failed receipt may be absent. Removal, receipt append, size read,
console copy, marker write or console-reader failure turns an otherwise
successful run into a failure without replacing an existing nonzero exit code.
Catchable interruption retains the existing INT=130 and TERM/HUP=143 statuses.

## Private dependency bootstrap

After immutable checkout and identity capture, every suite uses a private venv
created with `python3 -I -B -m venv --without-pip`. The job requires regular
CPython 3.14 on macOS arm64; it refuses other interpreters and free-threaded
builds. A stdlib-only installer reads the **checked-out** `uv.lock`. Its finite
package set is the 18-package import closure measured for `cleanup-helpers`:
annotated-doc, annotated-types, anyio, click, fastapi, pydantic, pydantic-core,
pydantic-settings, python-dateutil, python-dotenv, python-multipart, pyyaml, six,
sse-starlette, starlette, typing-extensions, typing-inspection, uvicorn. This is
an import set, not a resolved runtime environment: it supplies no optional
extras, command entry points or unimported metadata dependencies. A future suite
with new imports needs a reviewed set update. The pinned dispatcher still owns
suite validation; the bootstrap does not add suites.

Versions, artifact URLs, SHA256 hashes and exact byte sizes come solely from
that checkout's lock. Exactly one locked package per name is required. Selection
admits `cp314-cp314`, compatible older `cp3*-abi3` macOS arm64/universal2 wheels
whose deployment target fits the host, or `py3-none-any` wheels. No sdist, index
lookup, dependency resolution, pip, uv or ensurepip is used. Direct HTTPS to
`files.pythonhosted.org` is required; ambient proxies and redirects are refused.
Every download must match the locked size and SHA256 before ZIP contents are used.

Limits are 16 MiB per wheel, 64 MiB total downloads, 128 MiB total extracted
payload, 32 MiB per extracted file and 20,000 ZIP members total. A 300-second
alarm/deadline covers selection, venv creation, download, validation and
extraction inside the unchanged 30-minute job timeout; network reads also have
at most 20 seconds each. Missing/incompatible artifacts, network errors, hash,
size or cap violations, unsafe ZIP names (absolute/`..`/ambiguous paths), links,
special files, duplicate destinations and unsupported wheel data schemes fail
closed with a diagnostic and nonzero exit. Only ordinary files/directories are
accepted; `.data/purelib` and `.data/platlib` relocate into the private site.

All venv/wheel/temp files live under the existing build scratch. `HOME`,
`XDG_CACHE_HOME`, `TMPDIR`, `PYTHONUSERBASE` and pip cache paths point there;
`PYTHONNOUSERSITE=1`, bytecode writes are disabled and inherited `PYTHONPATH` /
`PYTHONHOME` are unset. No host, Homebrew, user-site or original `~/.cache`
installation occurs. Verified archives are removed after extraction. Bootstrap
output uses the existing capped probe/build/console streams; the existing EXIT
trap removes scratch, including partial bootstrap files, and records its receipt.
The live job must be updated only after independent review, QA and merge.

## Probe contract

From a checkout, using an existing Python 3.12–3.14 interpreter:

```sh
python3 scripts/mac_native/probe.py --suite truth --output /absolute/probe.json
```

Suites: `truth` (S0), `teardown` (S1 lifecycle), and `disk-sweep` (S2 cleanup).
`cleanup-helpers` covers S3. `supervisor` covers S6: four read-only toolchain
discovery rows precede scratch-contained focused Swift tests and a scripted
Stop escalation against a disposable child. It requires the job's existing
scratch TMPDIR; unavailable Swift >=6/developer directory/macOS SDK exits
nonzero without building. Commands share a 1200-second suite deadline, retain
at most 1 MiB of command output in memory and report only 4 KiB tails, within
the existing log/report/file caps. It installs no tools and changes no job
configuration. See [the app behavior and test scope](../../../app/mac/README.md#managed-daemon-stop-and-health).
The existing job accepts these suites without configuration changes.
JSON goes to stdout and the optional output path;
human observations go to stderr. Linux prints `darwin-only`, emits skipped
JSON and exits 0. Darwin findings, including a broken repo decoder or unavailable
mount API, are data. Internal exceptions, incomplete process-tree cleanup and
output errors exit nonzero. The original suites import stdlib only; the job
now supplies the private dependency set above for later authorized suites.

The probe imports the pinned checkout's `_LibProc._ProcBsdinfo` when possible;
otherwise it explicitly labels a byte-identical copy of the S0 base decoder
(`9ed24be93`). That fallback is historical, not an assertion about a future
changed checkout. The independent corrected layout includes `pbi_xstatus`
after `pbi_status`, following Apple's
[`proc_info.h`](https://github.com/apple-oss-distributions/xnu/blob/main/bsd/sys/proc_info.h).
The 64-bit mount API layout follows Apple's
[`mount.h`](https://github.com/apple-oss-distributions/xnu/blob/main/bsd/sys/mount.h).
Both decoder sizes and kernel byte counts are recorded. Each process reports
its own PID/PPID/PGID using `os`; child creation windows and a native `ps`
reference supply separate start-time/state evidence. Status is a momentary
sample, so two successive calls may legitimately differ. The probe's parent
spawns a child with `start_new_session=True`, and that child spawns and reaps a
grandchild. Cleanup sends TERM to the owned group, waits for the child to reap,
escalates only if needed, and checks both PID absence and group absence.

Other observations include `O_PATH`/no-follow flags, `/proc`/mountinfo presence,
raw `mount` samples, ctypes getmntinfo/statfs feasibility and mount points,
`df -Pi`/`df -i` header plus one row, and a fresh `$TMPDIR` case-collision trial.
The latter describes that temporary volume only; it must not be generalized
to all APFS volumes. macOS/architecture/Python/UID/RLIMIT_NOFILE facts accompany
the observations. Probe cleanup operates only on its own tree/temp directory.

Archive and collect `evidence/probe.json`, `probe.log`, `build.log` and
`identity.txt`. Record request → queue ID → exact build number/URL/result,
source SHA, suite, node, Python identity and scratch cleanup. SUCCESS alone
does not prove the observations or cleanup: inspect the JSON and identity.
S0 allocates one build; environmental correction permits at most three total.
A lost POST response never authorizes blind resubmission. Inspect the original
queue/build; do not use `lastBuild` as identity. Use a durable HappyRanch job for
a long wait/collection and report in-flight state rather than holding a session.
This job is separate from lint/static-only required PR checks and Product E2E;
no GitHub workflow or CI trigger is added.

## S1 teardown suite

```sh
python3 scripts/mac_native/probe.py --suite teardown --output /absolute/probe.json
```

On Darwin this imports the pinned product factory and macOS backend, records the
selected backend, launches a real parent → child → grandchild session group
through `prepare`/`launch`, samples RSS/CPU/process count and provenance once,
and calls normal `finish`. It records the complete receipt, clean/quiescent and
survivor fields, plus signals derived from the receipt's cleanup status (not
independent signal-delivery proof). Every spawned PID must independently return
ESRCH to `os.kill(pid, 0)` after product finish and before probe cleanup. JSON
checks carry individual PASS/FAIL; failed assertions exit nonzero. A separate
interpreter forces libproc loading to fail and verifies successful factory import
and passthrough selection using the product `PassthroughBackend` class and
`CapabilityReport.backend` returned by `probe()` (the fallback has no `name`).
The same teardown run compares the product's full BSD PID/PPID/PGID decode for
self and all three workers to their independently published `os.getpid()`,
`os.getppid()` and `os.getpgid()` values. It also masks only task counters on
real product observations to check P07 missing counters versus observed zero
through both the backend and descendant sampler, restoring the reader afterward.

Checked identity failures retain PID, returned/expected byte counts and numeric
errno/name in the product exception. A probe-only wrapper retains the first
eight failures, tagged launch/sample/finish; at most four distinct PIDs get a
later `/bin/ps` numeric PID/PPID/PGID/UID/RUID observation plus bounded
`getpwuid` name. Known worker membership is recorded separately; other rows
remain unknown descendants. These later diagnostics do not authorize skipping
any row. Build #3 at `4fa5e4b78f79b723893e3d82ea442fd57088309b` observed EPERM
for one unrelated PID; other foreign-UID rows were readable. It is not a UID
exclusion rule. Product EPERM reads now try identity-only
`CTL_KERN/KERN_PROC/KERN_PROC_PID` sysctl, validating the LP64 648-byte
`kinfo_proc`, requested PID and start time. ESRCH/successful zero-length means
gone; both reads failing or malformed fallback remains unknown and sticky.
Fallback rows participate in normal lineage/group membership, with unavailable
RSS/CPU (no invented counters or nfiles); a missing member counter makes that
tree aggregate unavailable, while fully observed zero remains zero.

The teardown suite additionally cross-checks sysctl PID/PPID/PGID/start identity
against independent libproc decoding for self/parent/child/grandchild. Its
`sysctl_fallback` records distinct host PID count (at most4096), read count and
numeric triggering errno counts, with no argv/env or PID list. This is observation
of successful fallback use, not a forced-permission test or frozen-app proof.
The ABI follows Apple's pinned
[`proc.h`](https://github.com/apple-oss-distributions/xnu/blob/xnu-11417.101.15/bsd/sys/proc.h),
[`sysctl.h`](https://github.com/apple-oss-distributions/xnu/blob/xnu-11417.101.15/bsd/sys/sysctl.h)
and public `vm.h`/type headers. Product initialization of the fallback also
cross-checks its own identity against libproc and OS PID/PPID/PGID.

Sample failure still attempts
normal product finish, recording its refusal and absence of a receipt honestly.
Finish is unchanged: when the census remains uncertain it refuses before group
termination and its direct-child wait can time out. The spec's current macOS
exception contract conflicts with its broad terminal-teardown/INCOMPLETE wording.
Returning a best-effort INCOMPLETE receipt alone would not preserve the current
supervisor admission gate for finish-only uncertainty. The manager must resolve
that contract/scope question before a separate lifecycle change.

Probe-owned TERM/KILL disposal runs before optional `ps`/account enrichment,
whose per-command two-second timeout and four-PID cap remain. Each worker records
its native PID/start-time tuple before spawning descendants. Rescue authenticates
that tuple afresh before each signal; an unreaped direct-child handle also covers
the root during partial readiness. ESRCH or reaping permanently retires a worker,
so reuse of its numeric PID cannot reactivate it. Unreadable/mismatched identities
are permanently excluded from signalling and reported as unknown residue, never
clean. Rescue uses individual identities rather than a saved process-group number.
Signals, retired workers and final original-worker absence are recorded separately;
a cleanup rescue never changes a product FAIL to PASS. These observations do not
provide an atomic kernel identity-and-signal operation.
Linux emits the same skipped JSON shape as `truth` and exits 0.

Product imports use stdlib only. `truth` observations retain their S0 meaning.
Native evidence at the repaired head: NOT RUN. Prior build #3 failed as described
above; Linux skipped output and lint are not native proof.
No Jenkins creation/reconfiguration, additional trigger, app build,
deployment or daemon restart is part of this slice.

## S2 disk-sweep suite

```sh
python3 scripts/mac_native/probe.py --suite disk-sweep --output /absolute/probe.json
```

The hyphenated name fits the existing shell identifier rule; only the pinned
Python SUITES allowlist/dispatcher changes. No Jenkins configuration change,
new job or trigger is needed. Native execution belongs to the program manager;
authorship and Linux skipped JSON do not spend a native build or prove Darwin.

The suite reads the real product Darwin mount set and checks unavailable, bad-layout
and malformed evidence retention, then calls real `sweep_org`
in dry-run mode over a private synthetic org with bounded SQLite ownership,
manifest and terminal-lineage evidence. A synthetic age clock admits TASK-1 and
retains recent TASK-2. Complete before/after snapshots must match: preview never
exercises unlink and cannot prove mutation. A separate private tree invokes real
`mutate(remove=True, scratch=True)` on a file/internal hardlink pair, symlink,
Unix socket and FIFO. A test-side guard rejects every leaf open; observed unlink
names and root removal prove all five leaves were removed. An outside symlink
target must survive. Four hardlink sibling drift cases (mode/size/mtime/nlink)
and six final-stat drift cases (swap/mode/size/mtime/nlink/ctime) require retention
with no unapproved unlink. Changes are injected by test-side syscall wrappers;
there is no production test-only seam.

All fixtures live in a private temporary directory inside the job checkout,
removed by its context manager; successful JSON additionally asserts removal.
Each fixture payload/manifest is <=4096 bytes; SQLite uses 4096-byte pages with
max_page_count=16 and no journal; the fixed table/row set cannot grow beyond
64KiB. The suite has a shared 60-second cooperative product deadline, bounded
case/diagnostic counts and a 64KiB serialized report cap before stdout/file
writes. Existing job per-file/log/timeout limits still apply. Linux emits skipped
JSON and exits0. This source probe does not establish frozen helper dispatch
(S3), workspace-cleanup scanning (S4), native parity until executed, or physical
space reclamation. Python units remain retired, integration skipped THR243seq42.

## S3 cleanup-helper probe

`python3 scripts/mac_native/probe.py --suite cleanup-helpers --output /owned/probe.json`
selects the reviewed S3 suite through the existing job's `SUITE=cleanup-helpers`
parameter. No job configuration or trigger changes are needed. Default execution
uses source modules and a private executable adapter with simulated `sys.frozen`:
**it is NOT frozen-app proof**. It checks all three helper parsers, closed-name
refusal, unchanged source argv, loader-only revision identity/change/unavailability,
a real supervised nonmutating dry-run worker over a private synthetic org, and
the real run-step command boundary retaining unknown scanner output. Git/owner
facts at that last boundary are test-side stubs; no actual worktree removal or
Darwin process-use clearance is claimed. Thirteen named checks share a 55-second
cooperative budget; child stdout is drained with a 64KiB cap per command,
fixtures are <=4096 bytes, SQLite is <=16 pages of 4096 bytes, and scratch is removed.
The default adapter advances only its test-side wall clock by two hours so the
private candidate is eligible; the unmodified product must still preview it
without removal. A supplied binary sees a recent fixture and must retain it.
The existing job still imposes the absolute 30-minute and file/log limits.

For a separately built, provenance-verified bundle, the same suite accepts
`--frozen-daemon /owned/happyranch-daemon/happyranch-daemon`. It then executes that
binary's helper parsers and supervised worker. The parent revision checks still
run in source Python; this is **not** proof of the frozen parent's own revision
or a complete frozen manual-preview invocation. Those require separately owned
bundle build/run evidence. Source runtime dependencies must already be available
to the job's Python; missing dependencies are an environment failure, never PASS.
The suite never builds a bundle or installs tools.

The earlier S3 probe-only limits were insufficient for a fresh freeze. The
reviewed template now proposes 90min/256MiB per file under THR-346 msg86; live
application remains manager-owned. See the toolchain section above for the
scratch-only pins and conservative Go line. Full packaging still needs
its separately authorized build/run allowance; no new job/trigger, host install
or workflow launch follows. Native Mac and frozen Mac bundle evidence remain
NOT RUN here.

On Linux, the normal dispatcher emits skipped JSON. For the explicitly allowed
source/simulated-frozen substitute, call the existing suite function directly:

```bash
python - <<'PYPROBE'
import importlib.util
spec = importlib.util.spec_from_file_location('mac_probe', 'scripts/mac_native/probe.py')
probe = importlib.util.module_from_spec(spec)
spec.loader.exec_module(probe)
report = {}
probe.cleanup_helpers(report)
print(report)
PYPROBE
```

Run that command under an external <=60-second timeout and output/file caps;
record it as Linux source/simulated-frozen logic only. Do not use Linux results
as native or frozen proof. Python units remain retired; integration stays skipped.


## Packaged app observation

`SUITE=packaged` / `python3 -B scripts/mac_native/probe.py --suite packaged`
is one source-only harness entry for a separately authorized Mac run. It builds
exact `SOURCE_SHA` with `prepare_web_originals.py` and the documented
`app/mac/scripts/build-app.sh` → `packaging/build_daemon.sh` path. It provisions
the existing pins only in job scratch, clears the job's PYTHON bootstrap controls
only for the freezer's documented environment admission, and installs with ditto
under scratch. It performs no signing, host install, login or release publishing;
no release/feed URL is supplied or baked by this suite.
Only this suite's build child appends `-modcacherw` to inherited GOFLAGS, so the
wrapper's private Go module cache remains removable by the existing outer EXIT.
The provisioner and parent environment retain their original GOFLAGS.
The completed build is consumed from `OUTPUT/HappyRanch.app` after the wrapper's
final move. Its fixed 29 resource paths/modes are checked against committed Git
blobs for that exact build SHA/tree, independently of live checkout contents.
On a resource verification failure, the wrapper writes the whole error list to
`diagnostics/resource-failure.json` (maximum49152B), preserves it as critical
bounded diagnostics, and the harness copies its parsed report, byte count and
SHA-256 into `probe.json.packaged.build_failure_evidence` before outer EXIT.
The entire list survives collection independently of the2KiB command tail.
Archive membership failures use that same dedicated error file and transport.
Before any ZIP member lookup, archive verification reports sorted `extra` and
`absent` lists, total counts, omitted counts, truncated-name counts and duplicate
count. Each list retains at most64 names; each name's JSON encoding is at most
256 bytes. The original archive failure remains a refusal, including unknown
macOS metadata members. These diagnostics survive build trap, harness capture
and the collected probe after scratch removal; they do not identify build29's
lost member names or prove an AppleDouble cause.
The final EXIT collector writes compact JSON so diagnostic rows do not expand
past its existing64KiB artifact limit; it preserves all parsed values.

`probe.json.steps` always has keys `1`–`8`, each with name and
PASS/FAIL/NOT_RUN plus bounded evidence. Linux reports every step NOT_RUN with
SKIPPED reason. The fields cover build identity; private installation/home;
launch; health + root HTML + one JS/CSS asset; a normal daemon task session and
cancel with parent/child PID/PGID census; frozen cleanup; stop and final census;
and outer EXIT cleanup. HTTP fetches prove serving, not browser rendering.

After steps 1–7 pass and the daemon stops, `packaged.update_tests` is a separate
required result for `swift test --package-path app/mac --filter
'UpdateGateTests|UpdateConfigurationTests'`. It imports the existing supervisor
toolchain discovery, scratch environment, Swift command, bounded command runner
and named-results helpers; the supervisor suite/filter is unchanged. Verbose
Swift Testing output identifies the actual types behind their display names.
PASS requires exit0, a nonzero completed test run and at least one
executed-and-passed child in each type, with passed suite terminals. The command
uses `--verbose --no-parallel` so Swift Testing suite start/end lines establish
child ownership. Swift Testing and XCTest skipped, cancelled or failed test/suite
results FAIL acceptance. Missing tooling/results, either absent type, timeout or output
overflow FAIL the packaged suite while preserving numbered/build evidence.
The command has at most 600s within a shared 4800s suite deadline and 1 MiB combined
output; the existing 90-minute / 256 MiB-file job envelope is unchanged. The report
keeps argv, exit code, output bytes/SHA-256, a 2 KiB tail and bounded per-test results.
On interruption, unavailable exit/output fields are null and the error is retained.
All SwiftPM products/cache/config/security, compiler caches, HOME and temporary
files remain in job scratch. Earlier packaged failure leaves tests NOT_RUN;
step8 still needs its real outer EXIT receipt. No Jenkins configuration changes.

Step4 requests JSON health at `/api/v1/health` and still requires `status ==
'ok'`; `/health` is a SPA fallback, not the JSON API. HTTP failures retain
method, path (without query), HTTP status, Content-Type and a JSON-safe body
prefix of at most 512 UTF8 bytes in the failed step's `http` field. Auth and
adapter/profile endpoint bodies are redacted; bearer values never enter the
report. Response byte caps remain unchanged. Malformed JSON/encoding fails
immediately. Transient readiness failures retain the last observation under
`packaged.health_readiness` and in the failed step, including on the45s deadline.

After health, step4 records `packaged.backend_selection` and refuses passthrough,
unhealthy selection or missing tree-kill capability before Connect/session launch.
The mandatory daemon stop/census and outer EXIT finalizers still run. Before
scratch removal, the report retains only the backend factory's allowlisted
selection/refusal log events: at most4MiB plus one overflow byte read, eight events of768 UTF8 bytes,
with bearer/credential redaction and explicit missing/truncated evidence.
Candidate constructor exceptions and unhealthy probe reasons remain distinct.

Session disappearance compares captured PID/start identities; it asserts group
absence only when the group leader belongs to that session's verified ancestry
and the group differs from the daemon's. Census rows include process state and
`ps lstart` identity (second resolution; same-second reuse conservatively fails).
`failure_survivors`, `post_cancel_survivors` and `post_stop_survivors` retain at
most32 rows plus total/truncation/status. Unreadable evidence is UNKNOWN and
fails; observed survivors, including unreaped zombies, fail. Known identities
remain in the final census even if they leave their original group. A shared
daemon PGID is never treated as session-private. No no-leftovers gate is waived.
The suite pins the live daemon's PID/start identity immediately after launch and
captures its currently observable descendants and ancestry-proven private groups
before failure/pre-quit snapshots and termination, independently of session
marker success. Captured descendants remain owned after reparenting or group
escape. Incomplete ancestry observation latches UNKNOWN through the final census;
a later empty table cannot certify cleanup.

Immediately after the successful strict build/archive verification, the suite
checks `build-receipt.json` against the shipping ZIP's source SHA/tree, name,
size and SHA256, and copies those exact bytes to
`$WORKSPACE/retained/<SOURCE_SHA>-<packaging-run-id>/HappyRanch-1.0.1-1.0.1-arm64.zip`.
It checks the copied size/hash again and writes `identity.json` alongside it;
the same identity is in `probe.json.packaged.retained_product`, including the
app inventory digest and app-executable, daemon and CLI component hashes.
Retention precedes install/launch, so a later probe failure still leaves the
verified product for the founder's Option A manual real-agent session. Verify
the ZIP size/SHA256 before extracting, then compare those component hashes.
This is an unsigned internal product, not a published release.

Only the newest previous ZIP and the current ZIP are retained. Before pruning,
the suite validates every entry in this at-most-two-directory namespace, its
identity and ordinary single-link files; unknown, partial or aliased contents
refuse rather than deleting them. The existing256MiB/file cap also applies to
the retained ZIP. No host path outside the existing workspace is written.
`config.xml.in` only replaces the named `evidence/` outputs at startup; its
EXIT trap removes the one `native-probe.*` scratch directory. Neither touches
the sibling `retained/` directory, and no workspace cleanup publisher is present.
ArtifactArchiver still selects only
`evidence/*.json,evidence/*.log,evidence/identity.txt`: retained ZIPs stay on
the Mac mini workspace, outside Jenkins artifact uploads. No job, trigger,
artifact pattern or host configuration change is required. A later successful
build can evict the older ZIP; the founder must use the recorded retained path
while it is still available, rather than substitute a rebuild.

The Jenkins fallback uses the bundle's own daemon, exact app argv, home cwd
and operational child environment, plus an explicit private TMPDIR for helper
workspace isolation. The bundled AppDelegate persists NSHomeDirectory/Library
on launch, so the harness cannot guarantee GUI HOME isolation in this context. AppKit launch and Quit are explicitly NOT_RUN;
step7 observes the equivalent bundled-daemon TERM5s/KILL2s stop and absence of
run-owned processes. The census retains only PID/PPID/PGID, never host argv.

Exit-only auth observation uses only the isolated Jenkins HOME. An authenticated
executor runs the minimal real task; otherwise the ordinary custom CLI Connect
route admits a declared deterministic scratch CLI. Its child consumes the full
prompt and returns its actual response during normal Connect conformance; the
wrapper transports that response. The real task creates a child and waits for
normal task cancellation. No store/eligibility edits, fake approval, production
seam or host credential access is used. `real_executor_session=NOT_RUN` records
the exact unavailable/unauthenticated status when that fallback is used.

Step6 invokes the frozen manual disk-sweep preview (including its worker
relaunch), frozen worktree-safety snapshot and PR1479 repository-git child protocol,
and observes the daemon's actual terminal cleanup receipt for a registered
scratch task worktree. Execution is distinct from reclamation: the normal safety
policy may retain that worktree, `worktree_removed` reports the actual result,
and disk-sweep deletion remains NOT_RUN. No gate is weakened to obtain removal.
A helper failure or missing candidate receipt fails the step.

Step8 is NOT_RUN at JSON emission because the existing outer EXIT trap has not
yet executed. After exact-build terminal observation, collect both archived
artifacts and run the source-side join (new output path):

```sh
python3 -B scripts/mac_native/collect_packaged.py --probe /owned/probe.json --identity /owned/identity.txt --source-sha "$SOURCE_SHA" --output /owned/collected-probe.json
```

The collector requires matching source/suite identities and joins the sole actual
`scratch_removed` receipt: true→PASS, false→FAIL, absent→NOT_RUN. Duplicate or
malformed receipts refuse. It preserves the archived originals and all other
steps. There is no predicted cleanup PASS or job configuration change. GUI/provider/signing/update
acceptance cannot be inferred from these narrower observations.

One invocation allows provisioning240s, web-original acquisition900s, build2700s,
installation120s, bounded startup/session/helper/stop phases within the existing
90min job. Individual command output is drained with a4MiB cap and2KiB retained
tail/hash/byte count; helpers have smaller caps, HTTP responses1–4MiB,
ps1MiB/8192rows, report60000B before dispatcher formatting. Existing256MiB/file
limits remain. Task-owned processes are stopped/reaped before return where
possible; any remaining census or teardown uncertainty fails step7. Outer EXIT
owns scratch disposal even on failure. No automatic resubmission is permitted.

Census diagnostics now retain the first 16 rejected LF-delimited `ps` rows, each
at most 512 bytes of ASCII JSON escapes (controls escaped, escape sequences never
split), with 1-based `line_index`, rejection `reason`, `truncated`, total
`row_count` and `rejected_count`. Each retained row also carries `row_bytes` and
`row_sha256` of the **full ASCII-escaped row**, before the 512-byte prefix cap.
At run finalization, later row copies are emptied (`row: ""`,
`report_truncated: true`) until the serialized report, including JSON re-escaping,
fits 58,000 bytes. The first rejected row's bounded exact prefix per distinct
payload digest is protected before any trimming, independently of report dict
order (later step results can precede earlier helper commands in the dict);
every snapshot keeps its indices, reasons, totals, full-row lengths/hashes and
INCOMPLETE/UNKNOWN status. This aggregate budget covers distinct as well as
repeated payloads and leaves 2,000 bytes below the unchanged 60,000-byte report
cap for the failure envelope/EXIT join; the collector still caps at 64 KiB.
No redaction is applied to these six requested
fields (`pid/ppid/pgid/stat/lstart/comm`); argv and environment are never requested.
Other subprocess/census failures retain only the exception class, avoiding raw
command output. Empty/header/bad-ID/bad-state/bad-date/control rows and row/byte
cap exhaustion remain INCOMPLETE; survivor observations remain UNKNOWN and
never certify absence from partial data. Empty `comm` remains a rejected row:
there is no captured evidence supporting it for this exact invocation.

The parser accepts `?` as a present process with unknown state, including state
suffixes. Source: [Apple adv_cmds ps/tasks.c `mach_state_table`](https://github.com/apple-oss-distributions/adv_cmds/blob/main/ps/tasks.c#L44-L45).
[Apple ps/print.c](https://github.com/apple-oss-distributions/adv_cmds/blob/main/ps/print.c)
explains `<defunct>`, parenthesised command fallback and `lstart`'s C-locale `%c`.
Those command names, spaces and PID 0 retain their identities. The portable row
fixtures are SYNTHETIC source-derived/malformed, not captured macOS output:
retained builds 34–37 and THR104/MEM531 archive evidence supplied no raw census.
The actual build37 rejected row remains unknown; `?` is a supported format fix,
not an asserted native root cause.

`commands.*.census_error` latches INCOMPLETE, preserves the first rejection
under `first`, and lists `sampling`/`finally` phases. A differing final rejection
is retained under `finally`; identical evidence is not duplicated. Sampling
failure stops further loop sampling but continues draining the owned child to
its normal exit or existing deadline/output cap. The final census still runs.
`exit_code` is the actual reaped child status (including signal status after
runner timeout/cap), alongside bytes/SHA256/tail of output actually read;
`error` and `cleanup_error` independently prevent PASS. Only the directly owned
process group can be killed without census evidence; escaped-group cleanup
remains unproven on an incomplete census. There is no absence claim.

The build result is stored before later checks. `packaged.build_output` records
planned scratch `output_dir`, `app_path` and `zip_path` before launch; these paths
alone do not claim that a file exists or survives EXIT. A zero-exit build's
verified ZIP is retained through the existing receipt/hash checks before census
uncertainty fails step1. `retained_product` remains the durable workspace-copy
identity. Failed steps keep census evidence or reference the recorded command
via `command_result_key`; a failing checked command not yet assigned keeps its
result under the step's `command_result`. Initial census refusal now records
step1 FAIL, and post-cancel/pre-stop UNKNOWN still fails teardown. Later failures
never discard the prior build result or verified ZIP. The existing collector
preserves these additive fields; its 64KiB cap and Jenkins config are unchanged.

The removed portable manual harness checks (outside retired Python units/required CI) covered Linux
skip fields, census selection, command failure/output/time bounds, patch-bearing
freezer argv, child-only Go cache flags, exact-source resource/ZIP mutation
rejection, complete failure-list collection, completed app location and final
EXIT receipt collection, bounded/redacted HTTP diagnostics, readiness failure
observations, and exact shipping-copy retention through the existing EXIT trap.
They neither build nor execute the product.

## S7 case-safety suite

```sh
python3 -B scripts/mac_native/probe.py --suite case-safety --output /owned/evidence/probe.json
```

The existing string `SUITE=case-safety` selects the new module through the pinned
dispatcher. No job configuration, dependency, tool or cap change is needed.
Manager-owned native execution is a later leg; this PR consumes no native build.
Linux emits the standard `darwin-only` skip and exit0.

On Darwin, `case_insensitive_apfs_fixture` uses the existing statfs layout and a
real alias lookup to require APFS with case-insensitive behavior in the build's
checkout scratch. Wrong filesystem/case mode fails rather than claiming proof.
Named expected/actual rows cover `artifact_leaf_alias`, `artifact_folder_alias`,
`artifact_nested_leaf_alias`, `artifact_exact_overwrite`, `artifact_route_400`
(including no audit on refusal), `custom_skill_refusal_preserves_alias`,
`artifact_alias_before_replace`, `artifact_no_temporary_residue`,
`manage_repo_early_validation` (HTTP422, unchanged canonical bytes, no writer, git
or bootstrap), `context_builder_early_validation`, `context_builder_lowercase_pull`,
and nine `repo_parser_*` grammar rows. `private_scratch_removed` records removal.

The real store, frontmatter parser and route handlers run in-process with private
files. Only git/network, workspace bootstrap, post-success audit and native-writer
bookkeeping are isolated; this is not live route/auth or frozen-app acceptance.
The suite uses only stdlib plus imports from the existing 18-package set.
Fixtures are fixed-count and each payload is below 4096 bytes; no database is
created. Its complete report is checked below 60000 bytes before stdout/output.
There are no external commands or waits in the suite. All fixture writes are
inside one temporary directory under the checked-out source in build scratch,
removed before success. Template 90-minute, 256 MiB file, 4 MiB log and 64 KiB identity/
probe limits remain. Namespace checks do not claim to serialize racing external
renames or simultaneous differently-spelled writers.

## S5 repository refresh probe

`python3 -B scripts/mac_native/probe.py --suite repo-refresh --output /owned/probe.json`
selects `SUITE=repo-refresh`. Linux emits skipped JSON and exits0. Darwin uses
the real macOS process-group backend, HostSessionSupervisor, native producer
reservation/audit preparation object and shipping refresh/completion path.
A private bare origin and writer advance one commit beyond a tracked clone;
named expected/actual rows require a healthy BEST_EFFORT probe, stale clone,
actual Git admission, true refresh, exact new HEAD, Boolean-quiescent receipts,
zero reported survivors and closed preparation. A real passthrough negative
must leave the clone stale without opening a repository obligation.

The suite uses only stdlib and the existing locked 18 bootstrap wheels, local
Git, a private HOME/config and `$TMPDIR` scratch. It performs no network/daemon/
frozen-app operation. Fixture Git commands have five-second deadlines and
file-backed output capped at 4096 B; each product batch retains its original 30s budget.
The suite has a 120s alarm and a 16KiB report cap; ordinary/catchable completion
removes scratch. The existing job owns outer interruption cleanup. No job
configuration, dependency or trigger changes; native Jenkins and frozen-app
acceptance are separate authorized legs. Quiescence remains BEST_EFFORT: a
descendant escaping both group and identity-safe census may go undetected.

## S9 inode telemetry probe

`python3 -B scripts/mac_native/probe.py --suite inode-telemetry --output /owned/probe.json`
registers `SUITE=inode-telemetry` in the existing dispatcher. It needs only
stdlib Python, `/bin/bash`, `df`, `awk`, `uname` and `tee`, all already present
on macOS. No dependency, job configuration, host or trigger change is needed.
Only a separately authorized native leg operates the Jenkins job.

The `inode-telemetry` suite runs all 12 rows: nine portable fixtures followed
by three real-df checks. `suite_inode_telemetry.py` extracts the shipping
`observe_tmp_inodes` function without sourcing/running `local_ci.sh`. The
`inode_telemetry_fixtures` report section contains `gnu_low`, `gnu_warning`,
`bsd_blocks_high_inodes_low`, `bsd_inodes_high_blocks_low`, `bsd_large_total`,
`gnu_malformed`, `bsd_malformed`, `df_unavailable` and `uname_unavailable`.
Apple `/bin/bash` then executes that function against real `/bin/df -Pi`
for a private directory inside the job's `$TMPDIR`; test-side `tee` saves the
same sample for independent column
comparison. Named rows carry expected/actual values: `real_df_inode_values`
compares used/free/total/percent with BSD inode columns 6–8 and their sum;
`real_df_advisory_exit` expects 0; `real_df_warning_threshold` checks the 90%
warning against the actual inode percentage. The report retains the df sample,
advisory text and Bash version. A failed row exits nonzero.

Each Bash command has a five-second deadline, incrementally drained output
capped at 16KiB and kill/reap on failure. Snapshot reads are capped at 16KiB;
the successful suite report is capped at 32KiB before the dispatcher's formatted
JSON (below 64KiB). Scratch is removed on ordinary/catchable completion; the
existing job owns outer interruption cleanup and all file/log/time limits.
No whole CI, build, daemon, external HOME/cache write or frozen bundle is used.
On Linux the dispatcher emits its expected skipped JSON and exits0.

The same nine portable fixtures can also run on their own with
`python3 -B scripts/mac_native/suite_inode_telemetry.py` (see `docs/operations/local-ci.md`).
They prove parsing/advisory behavior only; native Mac, frozen-app acceptance
and Product E2E require their separately owned evidence.


## S4 cleanup-process-use suite

`scripts/mac_native/suite_cleanup_process_use.py` owns the one extensible S4
suite, registered as `cleanup-process-use`. PR2 extends this same module with
scratch/report and existing root consumers. It needs only stdlib in addition to
the unchanged locked 18-wheel job
bootstrap; no job parameters, dependencies, host tools or timeout change.

| Rows | Boundary and required outcome |
| --- | --- |
| BSD mount / spaces / empty / malformed / relative / truncated × three shipping parsers; self location | Execute actual embedded/nested functions and source definitions in a path with spaces, with PATH containing only python3. Invalid evidence refuses. No candidate action. |
| Shared class / exception / checked state, ABI, denied and loader rows | Single binding identity, pinned layout and numeric strict-read failures; simulated ctypes rows are labeled. |
| cwd / fd / fd-closed mmap / thread cwd | Owned native children supply PID and independent cwd/fstat ground truth. The mmap uses `trackfd=False` (CPython 3.13+); an independent native fd census must find no fd targeting held.bin before scanning. The shipping scanner must BLOCK with exit3 and the matching reference/PID, including a region hit for the fd-free mapping. |
| Idle | Clear only with complete evidence; otherwise UNKNOWN/exit2 with actual reasons retains. Public negative region coverage is currently unestablished. No idle PASS/eligibility claim. |
| Simulated EPERM / short / cap / churn / reuse / renamed inode (including unavailable path) / deadline | Test-side libproc/sysctl buffer/errno fixtures exercise shipping reader/scanner decisions. Known dev/inode inventory hits must still BLOCK when vn_getpath supplies an empty path; unresolved negatives retain UNKNOWN. These are not native permission proof. |
| Real EPERM | Actual kernel errno/PID evidence if observed; otherwise explicitly NOT OBSERVED. No host exemption or elevation. |
| Darwin receipt schema | Complete schema accepts, wrong platform/missing or incomplete lane/Boolean counters refuse; schema fixtures are not authenticated-job proof. |
| Scratch cwd/fd and idle | Shipping producer/database APIs seed disposable manifested scratch. Owned native children hold cwd/fd; reports must retain known references with zero actual reclamation. Idle requires complete global evidence for measured zero; denied/incomplete lanes retain with null counts. |
| Scratch simulated all-PID / boot / coverage / aliases / deadline / Linux fixtures | Different-UID syscall buffers prove scratch never adopts the worktree UID filter. Denial yields null counts and no consumer execution; mismatched boot and changing coverage refuse. Explicit procfs fixtures retain Linux results on Darwin; aliases preserve module/type identity. Simulated rows are not native evidence. |
| Root UNKNOWN | Actual shared scanner output reaches the real root consumer through recorded commands with a removal sentinel; prior owner/Git gates are isolated. UNKNOWN must reach the process gate and issue no remove command. |
| Observer / protected mounts / snapshot / preserved | Shipping read-only commands and metadata API, no findmnt/procfs fabrication. Offline preservation refuses at its remote-history gate. The observer with stripped binding fields must refuse with exactly `scope_or_marker_unset` after host collection, without a binding or owner receipt; this is missing-binding coverage, not owner-check acceptance. Snapshot/protected host evidence is checked separately. |
| Report size / optional overflow / irreducible overflow / early failure | Four portable `report_*` rows build all 60 existing portable plus 32 synthetic native and four regression rows, with 256-character paths, 64-bit identities and full diagnostic list bounds. The realistic worst case must fit below 28KiB with all rows and independent facts intact. Optional overflow retains them; deliberately oversized mandatory row data fails visibly with rows intact. Early failure still validates row status and retains cleanup facts. Synthetic encoding evidence is not native execution. |

The approved preview proves individual observation gates only. Idle `eligible`
at the candidate-runner boundary is **not proven**. Never invoke candidate
cleanup or `observe ... run` as a dry-run. Source-native acceptance and real
EPERM observation are separate from simulated evidence. Frozen-app acceptance
is **NOT RUN/out of S4**; external PATH python3 remains the installed skill's
existing prerequisite. Scratch remains all-PID, with EPERM and incomplete public
region evidence retaining. The source suite does not enable reclamation or
create tasks/jobs in a live org.

From an existing checkout/interpreter, portable fixtures (including synthetic
native syscall buffers) can run in under one minute without pytest:

```sh
python3 -B scripts/mac_native/suite_cleanup_process_use.py --fixtures
python3 -B scripts/mac_native/probe.py --suite cleanup-process-use --output /absolute/probe.json
```

The dispatcher cleanly skips on Linux (`platform=linux, skipped=true`). Native
Darwin requires the existing job-owned TMPDIR, records exact SHA/source hashes
and per-row expected/actual/provenance. A single 240s suite allowance includes a
reserved 10s owned-child cleanup window; command streams retain at most64KiB,
report at most32KiB. Only this suite uses compact JSON in the dispatcher (same
keys and values, no indentation); registration is unchanged. All 96 named rows
retain `name`, `status`, `expected`, `actual` and `provenance`. The suite measures
the exact final encoding, including completion/error fields and trailing newline.
Scanner-hit detail omits repeated paths already present in owned ground truth;
at most four PID/kind/device-inode hits, two reasons and 128 stderr characters
remain per worktree observation. Scratch and real-errno diagnostic lists retain
at most four distinct reasons, each at most192 characters (middle elision retains
the PID prefix and errno suffix). Scratch decisions, counts, coverage and boot
identity remain. Above28KiB, optional worktree hits/stderr/additional reasons and
protected-error diagnostics are explicitly listed in `optional_detail_omitted`
and removed first; worktree state, exit, lanes and the first reason remain.
Checks, source identities/hashes, child PID/start/cwd/device-inode ground truth,
ABI, boot UUID, scratch facts and cleanup facts are never removed by the cap.
`row_status` records observed/failed counts on success and every caught failure;
failure text includes those counts. An irreducible mandatory-evidence overflow
exits nonzero with `report_capped=true` and `evidence=INCOMPLETE`, preserving the
oversized rows instead of replacing them with a stub; it is never a passing
within-cap report. Build15's discarded-row failure remains historical evidence.
Children are released, TERM/KILL if needed, reaped and group
absence verified before fixture disposal; cleanup uncertainty exits nonzero.
Admitted kernel I/O is not hard-preemptible. Native execution is a separate
manager-owned leg: PR1 used1/3 (build14), PR2 receives execution2, one
held diagnosed correction; source changes never replenish or submit that budget.


## Environment sanitizer RED/GREEN (`SUITE=env-sanitizer`, THR-346)

This reviewed source suite extends the Python dispatcher through the existing
job's `SUITE` string parameter. Select an exact reviewed `SOURCE_SHA` containing
both this suite and PR1521's production fix/regression tests. The harness PR
alone does not include that fix. Native execution belongs to the manager's
single Founder-approved run (THR-346 msg114); source delivery submits zero runs
and grants no retry, Jenkins configuration change or app-bundle build.

The suite reuses the supervisor's toolchain discovery (Swift >=6), private
HOME/TMPDIR and Swift/Clang/SwiftPM cache environment, release/no-debug-info
Swift test argv, 32MiB per-file limit and incrementally drained command runner.
One 1200-second deadline covers discovery, fetch and both test builds; discovery
commands allow <=15s, ordinary Git commands <=30s and fetch <=120s, all clipped
to that original deadline. Each command has a 1MiB output cap and the existing
group-kill/reap finally path (up to3s additional reap time per command).
No toolchain is installed and no packaged app, daemon or Keychain operation runs.

RED initializes a fresh scratch repository and fetches only the reviewed constant
`1c9ac749b45b4a5cbfe82978659135b752c0cd42` from the same public HTTPS origin
as the job, using `-c credential.helper= fetch --no-tags --depth 1`. Inherited
`GIT_*` overrides are removed; system/global Git config and interactive/askpass
credentials are disabled. It verifies detached HEAD, overlays only the exact
SOURCE_SHA `EnvironmentSanitizerTests.swift`, then runs
`swift test --package-path <scratch-repo>/app/mac --filter EnvironmentSanitizerTests`
with private build/cache arguments. The original base test is restored and
checked with Git even after a failed command.

GREEN runs the same filter directly against the exact clean source checkout,
with separate scratch build/cache paths. Tracked cleanliness and HEAD are checked
before/after. Both named regression tests must report PASS with a nonempty
passing test-run summary and exit0. RED must exit positively nonzero, report the
specific `userAndLognameConditionalPassThrough` failure/issue, the USER or LOGNAME
pass-through assertion message and a nonempty failed test-run summary. Both Swift
function-name and display-label output formats are recognized; named outcomes
for `noExtraVariablesLeak` are recorded too. Compiler/linker errors, unrelated
failures, signals, zero selected tests and a passing RED cannot prove the bug.
Only attributable RED plus passing GREEN plus successful scratch disposal yields
`env_sanitizer.result=PASS` and dispatcher exit0.

The existing archived `evidence/probe.json` contains `env_sanitizer`: pinned and
observed base/source SHAs, Swift version/discovery, overlaid test SHA256, both
exits and named outcomes, restoration/cleanup receipts, and command evidence
with exact argv, output byte counts, full-output SHA256 and bounded excerpts
(first512/last1536 bytes). Full outputs stay within the command's 1MiB cap and
are discarded with scratch; incomplete commands record a null exit and bounded
error rather than a fabricated digest. Successful evidence reserves48KiB for
the dispatcher envelope. Cleanup is attempted on success, failure and catchable
interruption; host loss/SIGKILL retains the existing job cleanup limitations.
This proves source Swift test behavior only, not packaged-app login acceptance.

Portable fake-command checks, outside the retired Python suite:

```sh
python -B -m unittest scripts.mac_native.test_env_sanitizer -v
```

They exercise dispatch, verdict/evidence/cleanup, named assertion attribution
and credential-free pinned fetch argv. They do not execute Swift, fetch the
public repository or consume a native run.

## Connector LaunchAgent lifecycle (`SUITE=connector-launchd`, THR-360 C1+C2)

QA may select this source suite at the reviewed exact `SOURCE_SHA` using the
existing string parameter. Do not change the Jenkins config. The maker does
not run this job. Manager TASK-15950 step7 raises PR1's native cap from 5 to 6,
permitting exactly one future run (run 6/8) after round7 code review, for
independently authorized QA.
Builds 20,22,24,26,28 are all genuine failed/spent runs: domain selection,
print-disabled block, empty sentinel, bootstrap/session shape, then print-state
parsing respectively. Build28 passed install/bootstrap and then status refused;
the rejected raw print was not archived, so its exact state is unknown.
The goal ledger remains Mac mini 5/8 used; run 6/8 is charged only after execution.
This maker leg consumes zero runs. The founder allowance stays 8 total, with the remaining two
runs reserved for one combined later-slice acceptance and one reserve. If run6 fails,
PR1 runs end without further founder approval; the manager escalates with a
recommendation rather than running again. PR budget remains 1/10.
Review round-cap decision (code-review-gate-rules): EM FIX, exactly ONE further
round 7, NATIVE-3 only, source TASK-15950 step7. No round8 is authorized.

The suite calls the real `LaunchdServiceManager` with a unique UUID label
`ai.happyranch.connector-probe-<uuid>` and `/bin/sleep 300`. It writes a
per-user plist under the job's private HOME `Library/LaunchAgents` and directs
empty stand-in stdout/stderr to private scratch. It uses no network, daemon,
real connector, token, sudo or installed tool. The selected domain is the
actual OS user's `gui/<uid>`, or existing `user/<uid>` after an explicit
`Could not find domain for` response or exit 125 with `Domain does not support
specified action`. The latter can occur for SSH/Jenkins without an Aqua session.
User-domain fallback requires its own successful print; otherwise the error
names both diagnostics. Other GUI errors refuse. The selected domain is recorded
as `connector_launchd.domain`, and CLI status reports `domain` as well. Bootstrap
refusal is a failure, not a skipped/pass result or reason to escalate privileges.
The rendered plist explicitly declares `LimitLoadToSessionType` as the array
`["Aqua", "Background"]`. This permits both session types without changing the
domain-selection rules or `Disabled=true` semantics. The missing-key explanation
for build26 is hypothesis H1, not a proven native diagnosis.

Without GUI login, an explicitly started `user/<uid>` service runs for the
current boot/background session while that domain exists. Autoload of
`~/Library/LaunchAgents` after boot requires a GUI login; headless operation
requires an existing user domain and explicit start. The packaged Mac app runs
in the GUI domain. This probe does not prove reboot/logged-out persistence.

Checks: unique target absent -> install -> start -> running/PID -> SIGKILL
that PID -> new running PID via KeepAlive -> stop -> unloaded/not running ->
uninstall -> absent. The suite has a 90-second observation deadline, command
timeouts clipped to that deadline, 30-second start/recovery windows and a
15-second reserve. launchctl observations are streamed with a 1MiB cap; the JSON
contains fixed checks, numbers, domain, label, cleanup and capped context facts.
The sleep process writes nothing, so it cannot fill a log or reach the per-file cap.

A finally block always attempts bootout and checks absence, then removes only
that UUID plist, including on catchable interruption/failure. Cleanup starts only
after initial target absence was proven, so a pre-existing collision is preserved. Cleanup commands
have independent five-second deadlines plus at most three seconds each
for command-group reaping (up to sixteen seconds beyond the observation deadline). Incomplete cleanup fails the probe and records the partial receipt;
SIGKILL/host loss still cannot promise cleanup. launchctl may keep the label's
disabled override after uninstall; no private launchd database is edited.
Temp logs/scratch are removed by the owning temporary-directory context.
The scratch-removal assertion is recorded after disposal on the failure path
as well as success; a successful cleanup receipt never makes a failed probe pass.
This stays within the existing job timeout and per-file/log caps.

Before domain selection, `probe.json` records `connector_launchd.context`:
`uid`, `managername` (exit code and diagnostic), and `domains` keyed by
`gui/<uid>` and `user/<uid>` (each exit code and diagnostic). Each diagnostic is
capped at 512 characters, with the existing 1MiB command-output cap and 90-second
deadline unchanged. `selected_domain` and `connector_launchd.domain` start null
and are set only on successful selection. Earlier facts remain available if a
later context command or domain selection fails; unreached facts remain null or
absent. These diagnostic observations do not guarantee the domain stays usable.
After selection and before the first status/lifecycle step, context also records
`print_disabled` for the selected domain (actual exit code and at most 512
characters of diagnostic output). It starts null until observed. This command
shares the existing deadline and output cap; its code is recorded directly,
not inferred from a later parser exception.

Every lifecycle step retains bounded raw diagnostics in
`connector_launchd.status_observations`: `absence`, `install`, `start`,
`wait_running`, `recovery`, `stop`, `stopped`, `uninstall`, `absent`, and `cleanup`
contain their observed `print` and/or `print_disabled` records. Each record keeps
its actual exit code and the first <=2048 raw characters, including whitespace;
repeated polls replace that step's record with its last observation. Capture occurs
before status parsing, so parser failures keep the rejected raw text. Exceptions
record type and <=512 diagnostic characters plus raw output when available;
`excerpt: null` explicitly means the command supplied no output (for example,
the streaming helper's own timeout/cap exception). Failure stays failure.
This observes existing commands, adding no native calls or time allowance.
Only exact top-level `running` with a positive PID reports active/running.
`waiting`, `not running`, `spawn scheduled`, `xpcproxy`, `exited`, `exiting`,
`penalty box` and unknown nonempty states report inactive/PID zero, preserving
raw state in `sub_state` up to 2048 characters. Missing/empty state, unbalanced
braces/quotes, duplicate fields, malformed numbers and running without a valid
PID refuse. Quoted braces and escaped quotes/backslashes do not change nesting;
nested state/PID fields do not replace job state. The start/recovery loops keep
polling inactive/unknown states until their unchanged deadlines, and never turn
a timeout or parser failure into PASS. The 90-second/1MiB budgets remain.

Any start/bootstrap failure records `connector_launchd.start_failure` before
cleanup: `plist` contains mode, owner UID, current UID and rendered
`LimitLoadToSessionType`; `plutil` contains `plutil -lint <plist>`'s exit code and
at most 512 diagnostic characters. `launchd_log` runs `log show --last 2m --style
compact` with a predicate for launchd and the unique label, then filters retained
lines to that label and caps the excerpt at 4096 UTF-8 bytes. A nonzero observation
retains its actual exit and at most 512 diagnostic characters; exceptions/timeouts
retain their type and capped diagnostic. These read-only commands share the
unchanged 90-second deadline and 1MiB command-output cap. Exhaustion is recorded,
and never replaces the original start failure.

`probe.json` also includes `connector_launchd.checks`, the actual domain/PIDs and
`cleanup.service_absent`, `cleanup.plist_absent`, `cleanup.bootout_exit`, plus
scratch removal. Nonzero bootout is expected if already uninstalled, but only
a service-not-found print response proves absence. A successful stand-in proves
LaunchAgent lifecycle/recovery only, not connector readiness, credentials,
installer, sidecar, bundling, signing or packaged-app acceptance.

Focused fake-runner tests (outside the retired Python suite):

```sh
python -B -m unittest scripts.mac_native.test_connector_launchd -v
```

They observe plist/backup contents, modes, exact launchctl/systemctl argv,
platform refusal, real-shaped diagnostic parsing and clean CLI error output.
They do not contact a real service manager. Existing systemd integration tests
remain unchanged and SKIPPED under THR-243 seq42; no retired unit suite is run.

## Combined managed connector source suite (THR-360 C8)

`SUITE=connector-managed` extends the existing Python allowlist; the existing
Jenkins string parameter requires no configuration edit. This leg does not
submit a native run. The existing connector-launchd suite stays unchanged.

The suite requires the job's private HOME/TMPDIR and bootstrapped interpreter.
It proves both fixed service targets absent in user/<uid> and selectable
gui/<uid>, and both private plists absent before it owns any managed effects.
A collision, unavailable domain observation or occupied fixture port fails
closed; it never stops or removes a preexisting service. No UUID-label override,
subject monkeypatch or shared launchctl setenv is used.

An offline scratch venv/.pth references this checkout and the job's existing
locked packages. Import failure reports the exact missing module before a build
or installation; no network Python install is attempted. It uses the existing
`toolchain.provision` path (240s) with pinned Go1.23.12/GOTOOLCHAIN=local, then
builds the real checked-out Go command with CGO disabled, GOWORK=off and
-mod=readonly (<=2700s). Go module fetches may occur; no module/source change is
made. Lifecycle has <=240s inside one <=3300s suite budget, plus <=100s finally
cleanup. With the existing <=300s Python bootstrap this fits the 90-minute job.
Stop/restart/uninstall CLI calls allow <=120s for the two sequential agents,
still clipped to the original lifecycle deadline. Successful bootout can leave
`SIGTERMed` while the process exits: production stop and finally cleanup poll
print at <=0.5s intervals for <=30s after bootout per target, including the
confirming domain probe. Already-absent production stop does not bootout.
No ExitTimeOut or other plist key changes. Only not-found in an accessible
domain proves absence; denied/lost domains, malformed output and deadline
exhaustion refuse and preserve files/scratch. Sidecar stop settles before
connector stop in the CLI; uninstall/replacement waits before removing/writing.
Finally cleanup records each attempted target under `cleanup.settle` with
`last_print` (exit_code and <=2048-character raw excerpt) and `elapsed_seconds`.
The shared 100s cleanup cap includes scratch removal and can shorten a later
target's 30s allowance or the remaining removal time.
Build31 at `bc42318f` completed the native build and pre-stop lifecycle, then
failed at stop and immediate cleanup absence. The repaired head's complete
native lifecycle is NOT RUN in this maker leg.
Commands retain <=1MiB output each; excerpts are <=2048 characters for launchctl
and build observations and <=8192 for CLI results. Existing 4MiB job log caps and
256MiB per-file limits are unchanged. Exceeding a bound fails the suite.

Synthetic config/policy/enrollment/daemon-token files and an unavailable loopback
control endpoint drive the real `python -m runtime.remote_access.installer`
install/start/status, connector SIGKILL/KeepAlive recovery, stop/check-drift,
normal uninstall and uninstall --purge. Both plists pin the private HOME/TMPDIR.
The exact composite status is retained; sidecar readiness must be false with a
valid negative record, including launchd startup/retry states. Missing/corrupt
records cannot pass. A temporary wildcard TCP8443 listener checks refusal of
install/start/restart/enable and conflict reporting from status/check-drift;
it is closed on exit. No real daemon or tailnet/control server is started.
Raw bounded launchctl print/print-disabled observations accompany each lifecycle
step; finally cleanup reports exact owned-service/plist absence and scratch
removal. Only this suite's Go environment adds `-modcacherw` alongside
`-mod=readonly`, keeping downloaded cache directories writable without changing
modules. After service absence, scratch removal traverses literal directories
with no-follow descriptors, checks the created root identity, and unlinks
symlinks without following their targets. A permission error adds owner write
and execute only to its contained parent directory fd, then retries once;
regular files, outside targets and the scratch root's parent are never chmodded.
Traversal checks the same cleanup deadline per entry and refuses depth >=128.
`connector_managed.scratch_removed` is always a Boolean; `scratch_error` is empty
on successful removal or contains <=512 characters on failure/retention.
Removal failure remains a failed suite. Failed native cleanup preserves
uncertainty and fails; suite-local
retention is still subject to the existing parent job EXIT scratch removal.
Uncatchable termination/agent loss retains the existing job's limitations.

Claims require a separately authorized native run at an exact reviewed SHA.
This suite does not prove real tailnet enrollment/readiness, packaged-app
connector execution, login/reboot persistence or signing. Packaged-app acceptance
still depends on the separate THR-346 check pending founder approval. Budget for
this scratch-cleanup fix-forward leg: PRs 9/10, Mac mini 8/8 spent, zero submitted
runs. Build32 at `52fa59a9` passed lifecycle and final service/plist absence but
failed deleting its Go module cache, before recording the suite scratch receipt.
Its suite/job scratch residue remains unobserved and untouched. Further native
runs require Founder authorization; the repaired head is not native-verified.

Portable focused checks in the existing standalone venue:

```sh
python -B -m unittest scripts.mac_native.test_connector_managed scripts.mac_native.test_connector_installer -v
```

## MAC-1 product app-scheme suite

The existing `SUITE` string accepts dispatcher-registered **`app-scheme`** at
the reviewed source head; no Jenkins definition change is needed. It compiles
the real SwiftPM product, runs the P3-A media qualifier immediately, then runs all
tests in both native test targets, builds the one main SPA, and launches the
product's explicit synthetic qualification entry. A unit-test failure cannot suppress
the earlier media receipt.
It preserves fsynced individual page receipts and cancellation evidence even
on timeout. The report's `app_scheme.qualification` must be assessed, including
all per-event latency measurements; Jenkins process completion alone is not
native acceptance. The collected `probe.json` includes the bounded, hashed raw
Swift Testing ABI stream as `native_tests.event_archive` (`gzip+base64`); decode
and gunzip its `data` to reconstruct issue and lifecycle facts. This uses the
existing JSON artifact glob; the job definition is unchanged. See
[thresholds and limits](../../../app/mac/README.md#mac-1--mac-2a-main-app-scheme-transport-and-ownership).

Each Jenkins run and GitHub Actions unsigned build consumes the allowance
assigned to that PR; its body carries the current ledger including failures.
Prior exact-head code_reviewer APPROVE, an intent before
one POST, queue-to-executable build selection and the PR ledger remain required.
The maker performs no Mac build. No S0 allowance is renewed.


### P3-A round-5 test process isolation

Run 3 compiled every production/test target. An earlier real-quit fixture
permanently closed the shared Save worker registry in the XCTest process;
six bridge tests then threw `appClosed`, and the facade Save never reached GET.
The suite now runs `AttachmentSaveBridgeTests` with a class filter in a fresh
process, then the complementary XCTest remainder with that same class excluded.
Together these still execute the full inventory exactly once. Neither failure
nor timeout suppresses the remainder or Swift Testing. Both XCTest selections
share the existing 570-second library budget. The existing
`mac-native-xctest.json` contains each selection's full command/streams/timeout
diagnostics in `invocations` and aggregate `library_exit_code`; legacy top-level
command/stream fields describe the latest selection. Source census and exact
per-case start/outcome requirements are unchanged. No shipping lifetime or
assertion was relaxed. Local native execution remains NOT RUN.

### P3-A attachment media first case

`SUITE=app-scheme` now builds its scratch product with
`-DATTACHMENT_MEDIA_QUALIFICATION` and runs `--qualify-attachment-media` before
XCTest/Swift Testing. It refreshes a separate `attachment-media-receipt.json`
in the existing artifact directory, so later failure/timeout preserves the media
decision. The shipping build has no probe scheme/classes and rejects that entry.
No job configuration, trigger, signing, dependency or execution grant changes.

The receipt covers WAV, MP3 and system-generated H.264/AAC MP4 with independent
file-URL controls; short 206 continuation, play, direct 90% seek, rapid paused
seeks, stalled/abandoned loads; 16/160 MiB process-tree RSS including observed
WebContent/GPU/Networking XPC PIDs; and a cheap AVAsset resource-loader request.
Each seek is acknowledged before it starts and has separate ordered request,
capped-response, served-byte, reached (readyState/paused) and seek_end events.
Reached no longer ends byte observation. Each seek gets at most two seconds
paused observation with preload=auto; either seek may then explicitly play for
up to three more seconds in a separately labelled fetch window, then pauses.
Rapid-seek completion and passive observation must remain paused before that window.
Metadata preload resets for each case. Raw requested bounds and bytes through
the first target fetch are retained; later buffering is excluded. A prefix scan exceeding 8 MiB fails the
uncached seek; a buffered/small/unobserved seek is inconclusive. The short codec
cases can prove playback, while both large WAVs must prove uncached seeks.

PID attribution uses checked, compile-gated `pid_t` SPI getters from the probe's
own view/data store, as in WebKit MiniBrowser, plus exact same-user/new/lifetime
process cross-checks. It includes GPU decoding. Missing getters or surviving/
unattributed processes give not observed; no private KVC exception can crash the
probe. Baseline, candidate PIDs/start identities, teardown snapshot and every
ordered event remain in the receipt for reassessment. Shipping builds contain
none of this private code.
Only complete positive codec/control/seek/pause/bound/memory/abandonment evidence
selects the bounded scheme. A qualified negative is FAIL; absent controls or
unattributed WebKit XPC memory is INCONCLUSIVE. INCONCLUSIVE leaves the choice undecided and lists missing facts. Only a
qualified negative chooses AVPlayer for P3-B implementation/qualification.
The additive `result` is `SCHEME_QUALIFIED`, `WKWEBVIEW_QUALIFIED_NEGATIVE`,
`HOST_OR_HARNESS_CANNOT_PLAY_MEDIA` or `MISSING_FACTS`. Failed file controls
cannot qualify a sliced-codec negative. Policy rejection or a hidden/occluded
case without observed playback also stays INCONCLUSIVE/undecided; a separately qualified negative from
another codec retains its meaning. Controls that played but could not seek
remain missing facts. Successful observed playback qualifies despite hidden or
occluded window facts, which remain in diagnostics. play=true proves more than
one second of advancing time; start/end times and bounded play-after-seek
promise/errors are recorded. Policy rejection in that step remains a host limit. Run-4
replay remains INCONCLUSIVE/undecided for absent uncached-seek fetches. Exact
run-5 replay also stays undecided: both large-WAV seek90 fetches pass, while both
rapid paused seeks have no new fetch. All events/samples are retained with the
run-5 source receipt digest. Reached now awaits the real seeked event (existing
seven-second deadline), and each seek observes up to two seconds paused followed,
only if needed, by a labelled play_after_seek of up to three seconds. The rapid
paused state is captured before playback and through passive observation; the
play window ends paused and cannot turn an unobserved fetch into PASS.
Raw control and case diagnostics are retained by the classifier.

Round 4 records exception name/message (128/512 characters), play-promise
outcome and rejection, ready/network state, time/duration (null plus original
state when nonfinite), every fixture MIME's `canPlayType`, muted state,
document visibility and native window visibility/occlusion/key/application state.
The promise and clock observations each have bounded seven-second deadlines.
The probe requests regular activation, centers/orders its key window front,
uses visible inline media and explicitly mutes each source. Its existing
no-user-gesture setting and file-control directory read grant are retained.
These address plausible harness causes; run 2's actual cause remains unknown.
Apple documents that activation is not guaranteed; recorded observations own
the result. See the linked Apple/WebKit rationale in the Mac README.
Round 5 sets the public macOS 14 inactive scheduling policy to `.none` before
creating the qualification view and orders the window front regardless of app
activation. These disable background process throttling and request window
ordering; they do not guarantee a visible desktop or advancing media time.
Requested/read-back policy and actual visibility/occlusion/key/active facts stay
in the receipt. Continued hidden/occluded playback failure remains a host/harness
limit, INCONCLUSIVE/undecided. Apple/WebKit sources and limits are linked in the
Mac README. Shipping behavior and qualification decision rules are unchanged.
Full rules, buffer accounting, Mac-specific replacement consent and the proposed
three-run plan are in [the Mac README](../../../app/mac/README.md#p3-a-first-short-206-media-qualification).

The six original THR-413 seq45 slice runs are exhausted: rows 1–6 are Jenkins
#114–#119 (compile/fixture failure; test-target compile failure; seven Save
failures; one volume failure; one FAT32 failure; Darwin compile failure).
Founder THR-413 seq60 authorized four further runs, rows 7–10. Row 7, build
#120, compiled every target and passed Save XCTest 8/8 (including APFS disk-full
and FAT32 refusal), other XCTest 108/108 and Swift Testing 585/585. Its media
receipt was INCONCLUSIVE: readyState 4/play resolved/time zero in a hidden,
occluded, inactive window. P3-A merged at `f8aec974`.

| Row | Jenkins build | Observed result |
| --- | --- | --- |
| 8 | #121 (454 s), d0d06e90 | FAILURE: all targets compiled; Save XCTest PASS; Swift Testing 585/585; other XCTest crashed with SIGPIPE (signal 13) in HomePipeTransportTests.testMixedProtocolVersionRefusesAdmission (passed run 7), later cases NOT RUN; npm ci ECONNRESET, app-scheme page checks NOT RUN; media INCONCLUSIVE/HOST_VISIBILITY_UNAVAILABLE with HOST_WINDOW_NOT_VISIBLE at 8 s, zero media facts observed |

Rows 9–10 remain manager-owned; 10 is the last P3 run. The two feature-root
final-QA runs remain separate. [PR #2023](https://github.com/t-benze/happyranch/pull/2023)
and [PR #2100](https://github.com/t-benze/happyranch/pull/2100) retain the pinned
ledgers; no run is started by this change.

### P3-B bounded media path

The manager selected WKWebView using run-5 playback/direct-seek evidence and
no qualified negative. `SUITE=app-scheme` now routes synthetic codec cases
through the production `AttachmentMediaBridge` and `AttachmentRangeReader`:
64 KiB sniff, at most 512 KiB per 206, four native read slots, four registered
owners, one active plus one replaceable pending request each, exact size/ETag,
8 MiB initial metadata limit, cancellation and registration retirement. File-URL
controls remain independent. The product gate remains OFF and large uploads
remain OFF. The original native workloads still run after an inconclusive
media phase.

Before media, an owned `/usr/bin/caffeinate -u -t 220` process requests bounded
display wake, with launch/exit recorded as `display_wake_assertion`; it is terminated
at phase exit. This is no system setting, install or live job-config change.
The app activates/orders its qualification window and waits at most eight
seconds for active/key/visible occlusion plus visible page. Missing visibility
records `HOST_WINDOW_NOT_VISIBLE` but no longer ends the media phase: every
case is attempted under the unchanged 210-second child/220-second phase bounds.
Page visibility and native active/key/visible/occlusion state are recorded at
activation and each case start/end (including abandonment and error paths).
The receipt labels `hidden_page_observations`. Qualification stays strict:
only observed facts count, unobserved facts stay in `missing_facts`, and the host
deadline still holds `HOST_VISIBILITY_UNAVAILABLE` with no qualified negative.
Runs 4/5 played while hidden; 3/7 stalled, and 8 stopped before playing.
Display/session scheduling is a hypothesis, not a proven cause.

Shipping HomePipeTransport already sets F_SETNOSIGPIPE on its write descriptor.
The test peer now protects its opposite reply writer the same way, returning
EPIPE on closed-reader writes; protocol refusal assertions remain. Run 8's npm
ECONNRESET is transient. npm ci retains its 240-second bound and npm fetch retries;
no whole-command retry (which could replay lifecycle scripts), Mac change or
Jenkins job/configuration change is added.

Current cases add paused 10/50% positions before 90%, two rapid paused seeks,
preload demand at the latest position, real page reload, truthful unsupported
track error, stalled abandonment and 16/160 MiB memory through the production
owner. The round-9 fetch observation remains; an explicit-play follow-up cannot
satisfy a rapid **paused** fetch. Missing post-intent bytes remain INCONCLUSIVE.
All three WebKit process roles must still be attributed and the plateau measured.
Probe-only transport, selectors and observers remain compile-gated out of shipping.
See [the Mac path contract](../../../app/mac/README.md#p3-b-gated-bounded-wkwebview-media-resources)
for wire objects, queue/byte accounting and native case boundaries.

New native compilation/execution and memory/codec qualification are **NOT RUN**
in the Linux authoring task. Wider MP4/MP3 VBR/WebM and real connector matrices
remain NOT RUN. Portable tests are receipt/JS evidence, not playback proof.
The job's per-file limit remains 256 MiB; full 1 GB native Save remains NOT RUN.

The native workload also creates two small job-owned images with system
`/usr/bin/hdiutil`: 128 MiB APFS with bounded allocated filler leaving 4–16 MiB
free (recorded and checked), for a 64 MiB Save that must fail with `diskFull`
(or truthful uncertainty), and 64 MiB FAT32 for `filesystemUnsupported` before
GET. Both preserve an existing sentinel and require no owned partial/overwrite.
Images and mountpoints live only under suite scratch; attach uses `-nobrowse
-noautoopen -mountpoint` with no sudo/install/Finder. Both test libraries receive
the fixture paths. Fixture setup failure is recorded and cannot suppress the
ordinary native workload. Cleanup reconciles partial attach by exact image path,
detaches only owned devices, verifies absence then deletes the image even after
workload failure. Failed detach fails cleanup and preserves scratch inside the
suite rather than recursing through a mount. The job's outer EXIT trap still
removes its scratch; preservation does not extend beyond the suite. These cases
and all macOS behavior remain NOT RUN.

Images use blank read/write `-type UDIF`, `-layout GPTSPUD -fs APFS`
for APFS and `-layout NONE -fs FAT32` for FAT, and DOS-safe label `HRSAVEPROBE`. The 64 MiB FAT32 image exceeds
Apple's 32.5 MiB minimum for forced FAT32. Attach uses `-readwrite -owners off`
and an owner-private 0700 mountpoint; production filesystem preflight is unchanged.
After attach, `attachment_volumes` records euid/egid, mountpoint owner/mode,
Darwin statfs filesystem/read-only flags/free space and create/remove probe errno.
A read-only/wrong filesystem or failed write probe fails setup with these facts.
Run 4's FAT EACCES is a fixture permission failure; old ownership facts are absent.
The APFS image avoids run 4's HFS+ capability refusal before GET. Run 5 passed
that disk-full case; FAT returned cleanupUncertain and left an owned file.
Rename-unstable identity is a source-supported inference; the exact failing inode
comparison was not logged.
Before allocating any file, Save now requires valid persistent-ID/exclusive/swap
capabilities from the retained directory (Apple SDK declarations and APFS/HFS+/msdos
assumptions are linked in the Mac README). The live probe still checks identity;
cleanup uncertainty cannot be hidden by its original failure.
When creation succeeds but the initial descriptor identity read fails, Save closes
that descriptor and reports cleanupUncertain without unlinking an unproven path.
The native FAT test also requires constructor refusal and an unchanged directory
snapshot. Corrected native
fixtures are NOT RUN. Each create/attach/info/detach receipt
records argv, nullable exit code, 30-second timeout and at most 4096 stderr bytes;
a failed first image does not prevent trying the second. Exact-image info plist
validation and verified detach still gate deletion. Compiler receipts additionally
archive every captured `error:` line as gzip+base64, independent of the bounded
human-readable context; existing command/artifact limits remain unchanged.
