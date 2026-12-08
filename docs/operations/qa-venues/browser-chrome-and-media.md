# Chrome launch and named attachment media venue

This B06 recipe qualifies venue startup for the [large-attachment contract](../../specs/2026-12-04-large-thread-attachments.md).
It runs only the existing first `main` case, `download_names`, in Chrome and Firefox.
It records decoder availability but does not qualify playback, seeking, shipping composers/viewers, memory, slow links,
or the combined acceptance campaign. QA TASK-20894's Chrome receipts failed before
cases at `DevToolsActivePort`; its twelve Firefox media-dependent rows lacked fixtures.

The separate [shipping-page group](shipping-attachment-page.md) reuses this
browser/codec setup to drive actual composers and the viewer. Only that group's
explicit `--shipping` (or `--run-group shipping`) venue option enables uploads in the disposable synthetic
org; this smoke recipe and the venue's default remain off.

For combined acceptance, use the [one-group launcher and finite matrix](shipping-attachment-page.md#commands-and-ownership):
`attachment-transport-venue.py SCRATCH DIST MEDIA_DIR --run-group GROUP --browser BROWSER --out OUT --tmp PROFILE`.
Each invocation creates its own fresh synthetic venue and stops it after that
browser/group exits. For each browser, run three shipping / main pairs, then
memory once and slow once, with 16 distinct venues in total. Shipping never
touches a main/memory/slow runtime; those groups keep uploads off. The browser
runner rejects transport groups in a shipping-enabled venue and any group that
differs from the launcher's manifest marker. New profiles on an old shipping
daemon do not satisfy isolation. Preserve per-case failures and the bounded
base-comparison disposition; never retry until pass. F01/F02 remain
UNPROVEN/intermittent, and this isolation makes no claim about their cause.

## Prerequisites and isolation

- A guarded task worktree at the candidate integration SHA, Node **24**, `npm`,
  project-supported Python 3.12–3.14 and `uv`. Run commands from that worktree root.
- Linux x86_64 for the pinned encoder below, installed `google-chrome` on PATH,
  and the harness's existing Firefox paths:
  `/snap/firefox/current/usr/lib/firefox/{firefox,geckodriver}`. Neither browser is installed by this recipe.
- The installed Firefox Snap's `usr/lib/x86_64-linux-gnu` FFmpeg libraries and
  `/snap/mesa-2404/current/usr/lib/x86_64-linux-gnu` dependencies. The harness
  supplies these directories to Firefox's `LD_LIBRARY_PATH`, as the Snap's
  packaged launch environment does. No root, package install, replacement codec,
  browser sandbox change or GMP download is needed.
- At least 7 GB free task scratch, loopback listeners and normal browser sandbox
  support. No display, root, insecure-origin flag, or sandbox disablement is required.
- The current task's `TMPDIR` must be its private task scratch. Profiles and all
  daemon/runtime/config/fixture state stay there. The venue starts an empty synthetic
  org using its own HOME, daemon home, runtime and ephemeral port. It neither copies
  nor operates on the founder runtime, and does not enable large uploads.
- Network access to PyPI/files.pythonhosted.org and the existing locked dependency
  registries. No system FFmpeg installation or repository dependency change is needed.

Chrome uses `mkdtempSync('/tmp/hr-TASK-<id>-c.')` for its socket TMPDIR (0700,
exclusive creation). Its profile remains under `--tmp` in task scratch. Long
TMPDIR values otherwise produce `Socket path too long: .../SingletonSocket`.
Missing/invalid `DevToolsActivePort` now reports Chrome's bounded stderr tail and
exit/signal/spawn error, rather than a bare filesystem ENOENT. Normal completion,
exceptions and handled INT/TERM clean the owned browser processes/profile/socket
directory. SIGKILL/host loss cannot guarantee cleanup; preserve exact-path evidence.

Each browser also gets a new HOME and XDG config/cache/data paths beneath its
task profile directory. Firefox explicitly saves octet-stream, plain-text and
HTML downloads without a native file-handling prompt. These are venue settings;
the synthetic daemon retains its separate HOME.

The harness executes the Firefox Snap binary directly, rather than `/usr/bin/firefox`
or `snap run`. Direct execution does not apply the Snap's packaged library path.
On this host that previously left H.264/AAC unavailable, even though the Snap
already shipped FFmpeg. Firefox now uses those installed libraries and records
the resolved binary, driver, library path, exact `canPlayType`/`MediaSource`
codec queries and the `about:support` equivalent codec table in `codecPreflight`.
Every Firefox run, including smoke, fails before cases when H.264/AAC MP4 or
VP8/Opus WebM support is missing. Preserve that receipt and repair the venue;
do not drop the MP4 cases or change their codecs. The
[Snap's launch configuration](https://github.com/canonical/firefox-snap/blob/stable/snapcraft.yaml)
and installed `/snap/firefox/current/meta/snap.yaml` describe its library environment.

The on-disk wait keeps its 30 s deadline and exact-size/checksum checks. It
requires the latest browser download to be completed with the same filename as
the file on disk: Firefox's zero-byte placeholder must not be paired with the
previous download's completion. A rename between directory listing and stat is
retried within that deadline. No case assertions are changed. Receipts record
per-file wait times and the browser HOME/download paths. On a disk-wait failure,
`downloadWait` records the label, expected size, bounded directory listing and
Firefox's effective download preferences/target paths/states/errors. Preserve
that failure; a later successful run does not establish its cause or erase it.

The sequential-slice counter includes attachment/artifact payload routes and
`/attachment-stream/` responses, excluding the `bytes=0-0` identity probe. The
worker script `/attachment-stream-worker.js` is not a payload read: its update
check can overlap a real slice. Keep the exact one-open-payload assertion,
2 MiB slice limit, contiguous range coverage and complete size/SHA-256 checks.
A sensitivity control must overlap two actual payload responses; overlapping
only a worker-script request does not demonstrate a slice-concurrency defect.

## Media labels

`attachment-transport-venue.py` imports `.mp4`, `.webm`, `.mp3` files using their
filename stem as the label. All names below are case-sensitive.

| Label / filename | Generated representation | Consumer |
| --- | --- | --- |
| `fast` / `fast.mp4` | H.264 yuv420p + AAC, 1200 s; `moov` before `mdat` | `media_mp4_fast_start`, ownership/update cases |
| `tail` / `tail.mp4` | Same streams, `moov` after `mdat` | `media_mp4_tail_moov` |
| `clip` / `clip.webm` | VP8 + Opus, 1200 s | `media_webm`, paused seek, worker restart, fault/idle-player cases |
| `tone` / `tone.mp3` | MPEG Layer III, CBR 320 kbit/s, 3600 s | `media_mp3` |
| `tone-vbr` / `tone-vbr.mp3` | MPEG Layer III VBR quality 0, 3600 s | Additional fixture; existing main cases do **not** play this label |
| `wav` / `long.wav` | Venue's own pure-Python PCM s16le stereo, 48 kHz, 5200 s | `media_wav`, paused seek/idle players |

Do not supply a WAV file through MEDIA_DIR: the venue creates `wav` itself and
does not import `.wav` files. The generator encodes MP4/MP3 sources for two seconds,
then remuxes repeated real packets into large seekable files. WebM encodes the
full 1200 seconds continuously using the same seed 413, VP8/Opus codecs, frame
rate and bitrate settings. Stream-copy looping the finalized two-second WebM
repeats Opus end-discard padding inside the stream: Firefox 161 decodes the
source but fails at about two seconds in the looped fixture, including from
`file://` without product transport. The continuous encode removes that seam. No
sparse padding or third-party media content is used. Each imported fixture must
exceed 50,000,010 bytes and remain below 1 GB; `media_faults` already requests
`bytes=50000000-50000009` of `clip`. MP4 atom order is checked independently of
encoder flags. A manifest records encoding strategy, exact commands, sizes, SHA-256s and encoder
version; generated fixture hashes are evidence for that generation, not a promise
of identical bytes across encoder versions/platforms. Repeated content is not
qualification of arbitrary long-form media.

The optional install-free encoder source is the
[imageio-ffmpeg 0.6.0 Linux x86_64 wheel](https://pypi.org/project/imageio-ffmpeg/0.6.0/#files),
whose [upstream project](https://github.com/imageio/imageio-ffmpeg/tree/v0.6.0)
ships platform-specific FFmpeg executables. The generator downloads only that
wheel and verifies both hashes **before execution**; it extracts the named binary
and license into the new caller-owned tools directory, without importing/installing
the Python package. Provenance:

```text
wheel: imageio_ffmpeg-0.6.0-py3-none-manylinux2014_x86_64.whl
wheel SHA-256: c7e46fcec401dd990405049d2e2f475e2b397779df2519b544b8aab515195282
member: imageio_ffmpeg/binaries/ffmpeg-linux-x86_64-v7.0.2
binary SHA-256: e7e7fb30477f717e6f55f9180a70386c62677ef8a4d4d1a5d948f4098aa3eb99
version: ffmpeg 7.0.2-static (johnvansickle.com build, as reported by -version)
```

On another supported host, pass `--ffmpeg /absolute/approved/ffmpeg` instead of
`--tools-dir`; the manifest records that executable's hash/version. This recipe
does not establish provenance for a caller-supplied executable.

## Exact smoke commands

Each invocation creates a new private run directory under the task's TMPDIR;
the directories inside it must not exist. The finite supervisor owns the otherwise
nonterminating seed venue, waits at most 60 s for readiness, runs each browser
with `--group main --smoke`, then sends INT to **its own** venue group and waits
for shutdown. It never reads live runtime PID files. Each browser smoke has a
180 s supervisor deadline. It records commands/exits in `smoke-receipt.json`,
browser receipts and stdout/stderr under `$TMPDIR/b06-smoke`.

Run the following script as a durable `happyranch` job, not a foreground shell:

```bash
set -euo pipefail
run_tmp="$(mktemp -d "$TMPDIR/b06-run.XXXXXX")"
export TMPDIR="$run_tmp"
uv sync --frozen
./web/scripts/setup-worktree.sh
(cd web && npm run build)
python3 scripts/qa/make-attachment-media-fixtures.py "$TMPDIR/media" --tools-dir "$TMPDIR/media-tools"
python3 scripts/qa/smoke-attachment-browser-venue.py --scratch "$TMPDIR/b06-smoke" --media "$TMPDIR/media"
```

For example, export `QA_TASK_ID` and `QA_SESSION_ID` to the **current** injected
task ID and session proof (including when continuing another task's PR branch),
then execute this from the guarded worktree to write/submit the job payload:

```bash
python3 - <<'PY'
import json, os, pathlib
repo = pathlib.Path.cwd().resolve()
workspace = repo.parents[4]  # <workspace>/repos/<repo>/.claude/worktrees/TASK-ID
script = '''set -euo pipefail
run_tmp="$(mktemp -d "$TMPDIR/b06-run.XXXXXX")"
export TMPDIR="$run_tmp"
uv sync --frozen
./web/scripts/setup-worktree.sh
(cd web && npm run build)
python3 scripts/qa/make-attachment-media-fixtures.py "$TMPDIR/media" --tools-dir "$TMPDIR/media-tools"
python3 scripts/qa/smoke-attachment-browser-venue.py --scratch "$TMPDIR/b06-smoke" --media "$TMPDIR/media"
'''
payload = dict(task_id=os.environ['QA_TASK_ID'], session_id=os.environ['QA_SESSION_ID'],
               title='B06 browser launch and media smoke', script=script,
               interpreter='bash', cwd_hint=str(repo.relative_to(workspace)),
               review_required=False, persistent=True, max_runtime_seconds=900)
(pathlib.Path(os.environ['TMPDIR']) / 'b06-job.json').write_text(json.dumps(payload))
PY
happyranch jobs submit --org happyranch --from-file "$TMPDIR/b06-job.json"
```

Follow the jobs skill's blocked callback and authenticated terminal-receipt
procedure. Admission is not success. Preserve streams and exits; a launch failure
is not an executed codec/product oracle. Expected successful stdout includes:

```text
media fixtures ready: fast, tail, clip, tone, tone-vbr
chrome main media labels: fast,tail,clip,tone,wav
chrome download_names: PASS
chrome smoke exit 0
firefox decoder preflight: PASS H.264/AAC, VP8/Opus
firefox main media labels: fast,tail,clip,tone,wav
firefox download_names: PASS
firefox smoke exit 0
```

The script's exit is 0 only when both smokes exit 0 and graceful venue teardown
finishes. A venue supervisor exit -2 from its INT is expected; inspect daemon log
for completed shutdown too. Browser receipts have `smoke:true`, one case only,
the five required media labels and Chrome socket path/mode (448 decimal = 0700).
No media Play/seek assertion runs. The full `main`, `memory` and `slow` groups
remain separate QA commands; this slice does not rerun them.

## Teardown and limits

After a terminal smoke, confirm the recorded browser profile/socket directories
are absent and the recorded synthetic daemon PID is gone. If the supervisor
reports forced teardown, a timeout, or surviving/uncertain descendants, retain
scratch and report the uncertainty; do not infer quiescence from the parent exit.
Never target a live runtime or shared `/tmp` directory for cleanup.

Retain `media/manifest.json`, `b06-smoke/smoke-receipt.json`, both browser JSONs,
bounded stdout/stderr and their byte counts/hashes in the QA task's `output/`.
After confirming teardown and preserving evidence, remove only this run's
`$TMPDIR/b06-smoke`, `$TMPDIR/media` and `$TMPDIR/media-tools`; no shared cache or
other task cleanup is authorized. Interrupted output is not reused: choose new
names for another authorized smoke.

Retired Python units/Web Vitest, general integration and Product E2E are not
invoked here. Local CI and hosted lints remain separate mandatory publication
checks. This Linux venue supplies no Safari, screen-reader speech, physical
sound, installed GTK shell, Mac, mixed-load or protected-runtime-copy evidence.
No large-upload live enablement, deployment, live daemon restart or THR-413 post
is part of the recipe.
