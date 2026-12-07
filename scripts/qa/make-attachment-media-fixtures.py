#!/usr/bin/env python3
"""Generate synthetic named clips for attachment-transport-venue.py, without a system install.

See docs/operations/qa-venues/browser-chrome-and-media.md for the venue recipe.
Output and optional tool directories must be new; interrupted output is retained.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import pathlib
import platform
import shutil
import subprocess
import sys
import tempfile
import urllib.request
import zipfile

WHEEL = "imageio_ffmpeg-0.6.0-py3-none-manylinux2014_x86_64.whl"
WHEEL_URL = (
    "https://files.pythonhosted.org/packages/a0/2d/"
    "43c8522a2038e9d0e7dbdf3a61195ecc31ca576fb1527a528c877e87d973/" + WHEEL
)
WHEEL_SHA256 = "c7e46fcec401dd990405049d2e2f475e2b397779df2519b544b8aab515195282"
BINARY = "imageio_ffmpeg/binaries/ffmpeg-linux-x86_64-v7.0.2"
BINARY_SHA256 = "e7e7fb30477f717e6f55f9180a70386c62677ef8a4d4d1a5d948f4098aa3eb99"


def sha256(path: pathlib.Path) -> str:
    with path.open("rb") as source:
        return hashlib.file_digest(source, "sha256").hexdigest()


def download_ffmpeg(tools: pathlib.Path) -> pathlib.Path:
    if sys.platform != "linux" or platform.machine() != "x86_64":
        raise SystemExit("Pinned wheel supports Linux x86_64 only; pass --ffmpeg on other hosts")
    tools.mkdir(mode=0o700)
    wheel = tools / WHEEL
    with urllib.request.urlopen(WHEEL_URL, timeout=60) as source, wheel.open("xb") as target:
        shutil.copyfileobj(source, target)
    if sha256(wheel) != WHEEL_SHA256:
        raise SystemExit("Wheel SHA-256 mismatch; refusing extraction/execution")
    binary = tools / "ffmpeg"
    with zipfile.ZipFile(wheel) as archive, archive.open(BINARY) as source, binary.open("xb") as target:
        shutil.copyfileobj(source, target)
    if sha256(binary) != BINARY_SHA256:
        raise SystemExit("FFmpeg SHA-256 mismatch; refusing execution")
    binary.chmod(0o700)
    with zipfile.ZipFile(wheel) as archive:
        (tools / "imageio-ffmpeg-LICENSE").write_bytes(archive.read("imageio_ffmpeg-0.6.0.dist-info/LICENSE"))
    return binary


def mp4_atoms(path: pathlib.Path) -> dict[str, int]:
    """Read top-level atom headers only, independently of FFmpeg's command flags."""
    atoms = {}
    length = path.stat().st_size
    with path.open("rb") as source:
        while source.tell() < length:
            offset = source.tell()
            header = source.read(8)
            if len(header) != 8:
                raise ValueError(f"Truncated MP4 atom in {path}")
            size, kind = int.from_bytes(header[:4], "big"), header[4:].decode("ascii")
            minimum = 8
            if size == 1:
                size, minimum = int.from_bytes(source.read(8), "big"), 16
            elif size == 0:
                size = length - offset
            if size < minimum or offset + size > length:
                raise ValueError(f"Invalid MP4 atom in {path}")
            atoms[kind] = offset
            source.seek(offset + size)
    return atoms


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=pathlib.Path, help="new caller-owned MEDIA_DIR")
    encoder = parser.add_mutually_exclusive_group(required=True)
    encoder.add_argument("--tools-dir", type=pathlib.Path, help="new scratch directory for checksum-pinned FFmpeg wheel")
    encoder.add_argument("--ffmpeg", type=pathlib.Path, help="existing approved executable; its version/hash are recorded")
    args = parser.parse_args()
    output = args.output.resolve()
    output.mkdir(mode=0o700)
    ffmpeg = args.ffmpeg.resolve() if args.ffmpeg else download_ffmpeg(args.tools_dir.resolve())
    version = subprocess.check_output([str(ffmpeg), "-version"], text=True)
    commands = []

    def run(*options: str) -> None:
        command = [str(ffmpeg), "-hide_banner", "-loglevel", "error", "-nostdin", "-n",
                   *options[:-1], "-fflags", "+bitexact", options[-1]]
        commands.append(command)
        subprocess.run(command, check=True, timeout=120)

    # MP4/MP3 reuse encoded packets. WebM must encode continuously: looping a
    # finalized Opus stream repeats end-discard padding inside the long stream.
    with tempfile.TemporaryDirectory(prefix="attachment-media-", dir=output) as scratch:
        seed = pathlib.Path(scratch)
        video = "testsrc2=size=320x240:rate=25,noise=alls=60:allf=t:all_seed=413"
        audio = "sine=frequency=440:sample_rate=48000"
        run("-f", "lavfi", "-i", video, "-f", "lavfi", "-i", audio, "-t", "2",
            "-c:v", "libx264", "-preset", "ultrafast", "-pix_fmt", "yuv420p",
            "-b:v", "2M", "-minrate", "2M", "-maxrate", "2M", "-bufsize", "2M",
            "-x264-params", "nal-hrd=cbr:force-cfr=1", "-g", "25", "-threads", "1",
            "-c:a", "aac", "-b:a", "128k", str(seed / "av.mp4"))
        run("-stream_loop", "-1", "-i", str(seed / "av.mp4"), "-t", "1200",
            "-c", "copy", "-map_metadata", "-1", str(output / "tail.mp4"))
        run("-i", str(output / "tail.mp4"), "-c", "copy", "-map_metadata", "-1",
            "-movflags", "+faststart", str(output / "fast.mp4"))
        run("-f", "lavfi", "-i", video, "-f", "lavfi", "-i", audio, "-t", "1200",
            "-c:v", "libvpx", "-b:v", "2M", "-minrate", "2M", "-maxrate", "2M",
            "-bufsize", "2M", "-g", "25", "-threads", "1", "-deadline", "realtime",
            "-cpu-used", "8", "-c:a", "libopus", "-b:a", "96k",
            "-map_metadata", "-1", str(output / "clip.webm"))
        for name, quality in (("tone", ["-b:a", "320k"]), ("tone-vbr", ["-q:a", "0"])):
            run("-f", "lavfi", "-i", "anoisesrc=color=pink:sample_rate=48000:seed=413",
                "-t", "2", "-c:a", "libmp3lame", "-threads", "1", *quality, str(seed / f"{name}.mp3"))
            run("-stream_loop", "-1", "-i", str(seed / f"{name}.mp3"), "-t", "3600",
                "-c", "copy", "-map_metadata", "-1", str(output / f"{name}.mp3"))

    files = {}
    for name in ("fast.mp4", "tail.mp4", "clip.webm", "tone.mp3", "tone-vbr.mp3"):
        path = output / name
        if not 50_000_010 < path.stat().st_size < 1_000_000_000:
            raise ValueError(f"{name} must be >50 MB and <1 GB; got {path.stat().st_size}")
        files[path.stem] = {"name": name, "size": path.stat().st_size, "sha256": sha256(path)}
    for name, fast in (("fast", True), ("tail", False)):
        atoms = mp4_atoms(output / f"{name}.mp4")
        if (atoms["moov"] < atoms["mdat"]) != fast:
            raise ValueError(f"{name}: unexpected moov/mdat order: {atoms}")
        files[name]["atoms"] = atoms
    manifest = {
        "ffmpeg": {"path": str(ffmpeg), "sha256": sha256(ffmpeg), "version": version},
        "wheel": None if args.ffmpeg else {"url": WHEEL_URL, "sha256": WHEEL_SHA256},
        "commands": commands, "files": files,
        "wav": "Venue generates long.wav itself: 5200 s, PCM s16le, stereo, 48 kHz",
        "encoding": {"clip": "continuous 1200 s VP8/Opus encode; no stream-copy loop",
                     "fast/tail/tone/tone-vbr": "stream-copy loops of 2 s synthetic sources"},
        "limits": "Synthetic media; generation/label smoke is not browser playback, seek or product acceptance",
    }
    (output / "manifest.json").write_text(json.dumps(manifest, indent=2) + "\n")
    print("media fixtures ready: " + ", ".join(files))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
