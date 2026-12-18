#!/usr/bin/env bash

# This file is the single executable source for workspace-cleanup eligibility
# and action control flow. Keep SKILL.md as prose only: never parse or evaluate
# Markdown to run cleanup commands.

_WC_RUNNER_SKILL_DIR="$(
  python3 - "${BASH_SOURCE[0]}" 2>/dev/null <<'PY_LOCATION'
from pathlib import Path
import sys
script = Path(sys.argv[1]).resolve(strict=True)
if not script.is_file():
    raise SystemExit(1)
print(script.parent.parent.resolve(strict=True))
PY_LOCATION
)" || _WC_RUNNER_SKILL_DIR=""
[ -d "$_WC_RUNNER_SKILL_DIR" ] || _WC_RUNNER_SKILL_DIR=""
_WC_SCAN_HELPER="${_WC_RUNNER_SKILL_DIR:+$_WC_RUNNER_SKILL_DIR/scripts/check_path_use.py}"

_WC_SAFETY_HELPER="${_WC_RUNNER_SKILL_DIR:+$_WC_RUNNER_SKILL_DIR/scripts/worktree_safety.py}"

_wc_refuse() {
  if [ "${WC_NATIVE_UNCERTAIN:-}" = 1 ] || [ -f "${WC_ATTEMPT:-}/evidence-failed" ]; then
    _wc_evidence_failure "native_capture_or_publication_uncertain"; return 3
  fi
  printf '{"decision":"%s","reason":"%s"}\n' "${2:-refused}" "$1"; return 2
}

# Every helper receipt is native bounded subprocess output, never invented API data.
_wc_native() {
  local sink="$1"; shift
  # A swallowed/subshell failure must not authorize another action or restore.
  [ "${WC_NATIVE_UNCERTAIN:-}" != 1 ] && [ ! -f "$WC_ATTEMPT/evidence-failed" ] || return 3
  local native_rc=0
  python3 "$_WC_RUNNER_SKILL_DIR/scripts/prepare_cleanup.py" evidence-capture \
    --output "$sink" -- "$@" || native_rc=$?
  if ! python3 "$_WC_RUNNER_SKILL_DIR/scripts/prepare_cleanup.py" capture-check \
       --output "$sink" 2> "$WC_TMP/capture-check-error"; then
    WC_NATIVE_UNCERTAIN=1
    { printf 'native capture/publication uncertain: %s\n' "$sink"; cat "$WC_TMP/capture-check-error"; } > "$WC_ATTEMPT/evidence-failed"
    return 3
  fi
  return "$native_rc"
}

# Only candidate census reads may retry. Redirect each attempt separately so
# a successful retry never feeds the first error line to a gate's JSON reader.
_wc_census_read() {
  local sink="$1" target="$2" rc=0
  shift 2
  _wc_native "$sink" "$@" > "$target" || rc=$?
  [ "$rc" -eq 1 ] || return "$rc"
  # cli._shared prints the HTTP response on stdout and exits 1. Require the
  # entire checked receipt, not a substring of a diagnostic or task brief.
  python3 - "$sink" "$@" <<'PY_CENSUS' || return 1
import json, re, sys
with open(sys.argv[1]) as stream:
    receipt = json.load(stream)
details = 'census_database_(busy|deadline)'
if sys.argv[2:4] == ['happyranch', 'tasks'] and '--cleanup-census' in sys.argv[4:]:
    details += '|cleanup_census_unavailable'
pattern = r'Error \(503\): \{[ \t]*"detail"[ \t]*:[ \t]*"(' + details + r')"[ \t]*\}\n'
if (receipt['argv'] != sys.argv[2:] or receipt['exit_code'] != 1 or receipt['error'] is not None
        or receipt['stderr'] or not re.fullmatch(pattern, receipt['stdout'])):
    raise SystemExit(1)
PY_CENSUS
  sleep 0.3 || return 1
  _wc_native "${sink%.native.json}.retry.native.json" "$@" > "$target"
}

_wc_evidence_failure() {
  printf '{"decision":"evidence_failure","reason":"%s"}\n' "$1"
  return 3
}

_wc_publish_eligible() {
  if ! WC_ELIGIBLE_SHA256="$(python3 "$_WC_RUNNER_SKILL_DIR/scripts/prepare_cleanup.py" eligible \
        --attempt "$WC_ATTEMPT" --scratch "$WC_TMP" --measurement "$1")"; then
    return 1
  fi
  export WC_ELIGIBLE_SHA256
  python3 "$_WC_RUNNER_SKILL_DIR/scripts/prepare_cleanup.py" validate-eligible \
    --attempt "$WC_ATTEMPT" --sha256 "$WC_ELIGIBLE_SHA256" || return 1
  # Compare against the held boundary; snapshot refuses substitution/drift.
  if _wc_is_cache; then
    git -C "$CONTAINING" status --porcelain=v1 -z > "$WC_TMP/published-status" || return 1
    cmp -s "$WC_TMP/published-status" "$cache_status_before" || return 1
    [ "$cache_source_before" = "$(_wc_source_digest "$CONTAINING")" ] || return 1
    python3 "$_WC_RUNNER_SKILL_DIR/scripts/prepare_cleanup.py" cache-index \
      --containing "$CONTAINING" > "$WC_TMP/published-index.json" || return 1
    cmp -s "$WC_TMP/published-index.json" "$WC_TMP/cache-index-before.json" || return 1
  fi
  _wc_snapshot_tree
}

_wc_restoration_proven() {
  [ ! -e "$WC_ISOLATED_CANDIDATE" ] && [ ! -L "$WC_ISOLATED_CANDIDATE" ] || return 1
  [ ! -e "$WC_ISOLATION_DIR" ] && [ ! -L "$WC_ISOLATION_DIR" ] || return 1
  _wc_snapshot_tree || return 1
  _wc_measure_path "$CANDIDATE" > "$WC_TMP/restored-measurement.json" || return 1
  python3 -c 'import json,sys; b=json.loads(sys.argv[1]); a=json.load(open(sys.argv[2])); sys.exit(0 if all(b[k]==a[k] for k in ("apparent","allocated")) else 1)' \
    "$bytes_before" "$WC_TMP/restored-measurement.json" || return 1
  git -C "$CONTAINING" status --porcelain=v1 -z > "$WC_TMP/restored-status" || return 1
  cmp -s "$WC_TMP/restored-status" "$cache_status_before" || return 1
  [ "$cache_source_before" = "$(_wc_source_digest "$CONTAINING")" ] || return 1
  python3 "$_WC_RUNNER_SKILL_DIR/scripts/prepare_cleanup.py" cache-index \
    --containing "$CONTAINING" > "$WC_TMP/restored-index.json" || return 1
  cmp -s "$WC_TMP/restored-index.json" "$WC_TMP/cache-index-before.json"
}

_wc_is_cache() {
  case "$(basename "$CANDIDATE")" in node_modules|.venv) return 0;; *) return 1;; esac
}

_wc_snapshot_tree() {
  WC_SNAPSHOT_NUMBER=$((${WC_SNAPSHOT_NUMBER:-0}+1))
  _wc_native "$WC_TMP/snapshot-$WC_SNAPSHOT_NUMBER.native.json" python3 "$_WC_SAFETY_HELPER" snapshot "$CANDIDATE" "$CONTAINING" \
    "$PRIMARY" "$WORKSPACE" "$WC_TMP/tree-boundary.json" >/dev/null
}

_wc_validate_isolated_cache() {
  python3 - "$CANDIDATE" "$WC_ISOLATED_CANDIDATE" "$WC_ISOLATION_DIR" \
    "$CONTAINING" "$WC_TMP/tree-boundary.json" "$PRIMARY" "$WORKSPACE" <<'PY'
import json, os, re, stat, subprocess, sys

candidate, isolated, isolation_dir, containing, snapshot_path, primary, workspace = map(
    os.path.abspath, sys.argv[1:]
)
uid = os.getuid()
cap = 200000

def mountpoints():
    result = set()
    try:
        with open("/proc/self/mountinfo", encoding="utf-8") as handle:
            for line in handle:
                fields = line.split()
                if len(fields) < 5:
                    raise RuntimeError("malformed_mountinfo")
                value = re.sub(r"\\([0-7]{3})", lambda m: chr(int(m.group(1), 8)), fields[4])
                result.add(os.path.abspath(value))
        return result
    except FileNotFoundError:
        proc = subprocess.run(["mount"], capture_output=True, text=True, timeout=5)
        if proc.returncode:
            raise RuntimeError("mount_table_unavailable")
        for line in proc.stdout.splitlines():
            match = re.fullmatch(r".+ on (/.*?) \([^()\r\n]+\)", line)
            if not match or os.path.normpath(match.group(1)) != match.group(1):
                raise RuntimeError("malformed_mount_table")
            result.add(os.path.abspath(match.group(1)))
        if not result or "/" not in result:
            raise RuntimeError("empty_or_incomplete_mount_table")
        return result

def identity(path):
    value = os.lstat(path)
    return [value.st_dev, value.st_ino, value.st_mode, value.st_uid]

def beneath(path, root):
    path = os.path.realpath(path)
    root = os.path.realpath(root)
    return path == root or path.startswith(root.rstrip(os.sep) + os.sep)

def accepted_uv_interpreter(path, relative):
    bin_dir = os.path.dirname(path)
    venv = os.path.dirname(bin_dir)
    if (os.path.basename(bin_dir) != "bin"
            or os.path.basename(venv) != ".venv"
            or re.fullmatch(r"python(?:3(?:\.[0-9]+)?)?", os.path.basename(path)) is None):
        raise RuntimeError("external_or_protected_symlink")
    config = os.path.join(venv, "pyvenv.cfg")
    config_stat = os.lstat(config)
    if (not stat.S_ISREG(config_stat.st_mode) or stat.S_ISLNK(config_stat.st_mode)
            or config_stat.st_uid != uid):
        raise RuntimeError("external_or_protected_symlink")
    homes = []
    with open(config, encoding="utf-8") as handle:
        for line in handle:
            key, separator, value = line.partition("=")
            if separator and key.strip().lower() == "home": homes.append(value.strip())
    if len(homes) != 1 or not homes[0] or not os.path.isabs(os.path.expanduser(homes[0])):
        raise RuntimeError("external_or_protected_symlink")
    resolved = os.path.realpath(path)
    try:
        target = os.stat(resolved)
    except OSError as exc:
        raise RuntimeError("external_or_protected_symlink") from exc
    if not stat.S_ISREG(target.st_mode):
        raise RuntimeError("external_or_protected_symlink")
    configured_store = os.environ.get("UV_PYTHON_INSTALL_DIR")
    if configured_store:
        uv_store = os.path.realpath(os.path.abspath(os.path.expanduser(configured_store)))
    else:
        data_home = os.environ.get("XDG_DATA_HOME") or os.path.join(os.path.expanduser("~"), ".local", "share")
        uv_store = os.path.realpath(os.path.abspath(os.path.join(data_home, "uv", "python")))
    interpreter_home = os.path.realpath(os.path.expanduser(homes[0]))
    if not (beneath(resolved, uv_store) or beneath(resolved, interpreter_home)):
        raise RuntimeError("external_or_protected_symlink")
    forbidden = [candidate, containing, primary, workspace, *expected["protected"]]
    if any(beneath(resolved, item) for item in forbidden):
        raise RuntimeError("external_or_protected_symlink")
    return [relative, os.readlink(path), resolved, target.st_dev, target.st_ino,
            target.st_mode, target.st_uid, target.st_size]

def protected_snapshot(paths):
    return {
        path: (identity(path) if os.path.lexists(path) else None)
        for path in paths
    }

def tree_snapshot(root_path):
    mounts = mountpoints()
    root = os.lstat(root_path)
    if not stat.S_ISDIR(root.st_mode) or stat.S_ISLNK(root.st_mode) or root.st_uid != uid:
        raise RuntimeError("invalid_isolated_root")
    root_dev = root.st_dev
    rows = []
    pending = [root_path]
    while pending:
        path = pending.pop()
        value = os.lstat(path)
        if value.st_uid != uid:
            raise RuntimeError("non_owned_entry")
        if value.st_dev != root_dev:
            raise RuntimeError("cross_device_entry")
        if path != root_path and path in mounts:
            raise RuntimeError("nested_mount")
        rel = os.path.relpath(path, root_path)
        if rel == ".":
            rel = ""
        if stat.S_ISLNK(value.st_mode):
            resolved = os.path.realpath(path)
            if resolved != root_path and not resolved.startswith(root_path.rstrip(os.sep) + os.sep):
                accepted = accepted_uv_interpreter(path, rel)
            else:
                try:
                    target = os.stat(resolved)
                except OSError as exc:
                    raise RuntimeError("external_or_protected_symlink") from exc
                if not stat.S_ISREG(target.st_mode):
                    raise RuntimeError("external_or_protected_symlink")
                accepted = None
        else:
            accepted = None
        rows.append([
            rel, value.st_dev, value.st_ino, value.st_mode, value.st_uid,
            value.st_size, getattr(value, "st_blocks", 0), accepted,
        ])
        if len(rows) > cap:
            raise RuntimeError("entry_cap")
        if stat.S_ISDIR(value.st_mode) and not stat.S_ISLNK(value.st_mode):
            try:
                with os.scandir(path) as entries:
                    children = [entry.path for entry in entries]
            except OSError as exc:
                raise RuntimeError("unreadable_entry") from exc
            pending.extend(sorted(children, reverse=True))
    return sorted(rows)

with open(snapshot_path, encoding="utf-8") as handle:
    expected = json.load(handle)
if set(expected) != {"tree", "protected"}:
    raise SystemExit(2)
if os.path.dirname(isolation_dir) != containing:
    raise SystemExit(3)
if os.path.dirname(isolated) != isolation_dir:
    raise SystemExit(3)
if not os.path.basename(isolation_dir).startswith(".workspace-cleanup-isolate."):
    raise SystemExit(3)
if (os.path.basename(candidate) not in ("node_modules", ".venv")
        or os.path.basename(isolated) != os.path.basename(candidate)):
    raise SystemExit(3)
if os.path.lexists(candidate):
    raise SystemExit(4)
isolation_identity = os.lstat(isolation_dir)
if (not stat.S_ISDIR(isolation_identity.st_mode)
        or stat.S_ISLNK(isolation_identity.st_mode)
        or isolation_identity.st_uid != uid
        or stat.S_IMODE(isolation_identity.st_mode) != 0o700):
    raise SystemExit(5)
root_rows = [row for row in expected["tree"] if row[0] == ""]
if len(root_rows) != 1 or isolation_identity.st_dev != root_rows[0][1]:
    raise SystemExit(5)
expected_protected = expected["protected"]
if protected_snapshot(expected_protected) != expected_protected:
    raise SystemExit(6)
first = tree_snapshot(isolated)
if os.path.lexists(candidate):
    raise SystemExit(7)
second = tree_snapshot(isolated)
if first != second or first != expected["tree"]:
    raise SystemExit(8)
if protected_snapshot(expected_protected) != expected_protected:
    raise SystemExit(9)
if os.path.lexists(candidate):
    raise SystemExit(10)
PY
}

_wc_delete_isolated_cache() {
  WC_DELETE_STARTED="$WC_TMP/delete-isolated-started"
  export WC_DELETE_STARTED
  python3 - --workspace-cleanup-delete-isolated-v1 \
    "$CANDIDATE" "$WC_ISOLATED_CANDIDATE" "$WC_ISOLATION_DIR" \
    "$CONTAINING" "$WC_TMP/tree-boundary.json" "$WC_DELETE_STARTED" "$_WC_RUNNER_SKILL_DIR/scripts" <<'PY'
import json, os, re, stat, subprocess, sys

from pathlib import Path
marker, candidate, isolated, isolation_dir, containing, snapshot_path, started, scripts = sys.argv[1:]
sys.dont_write_bytecode = True
sys.path.insert(0, scripts)
from prepare_cleanup import owner_idle
if marker != "--workspace-cleanup-delete-isolated-v1":
    raise SystemExit(2)
candidate, isolated, isolation_dir, containing, snapshot_path, started = map(
    os.path.abspath,
    (candidate, isolated, isolation_dir, containing, snapshot_path, started),
)
uid = os.getuid()
cap = 200000

# The caller has already moved the candidate into private isolation. If the
# platform cannot keep traversal rooted in opened, no-follow directory
# descriptors, refuse before recursive deletion; the caller then attempts a
# restoration that can fail and leave the candidate isolated.
required = (os.open, os.stat, os.unlink, os.rmdir)
if (not hasattr(os, "O_DIRECTORY") or not hasattr(os, "O_NOFOLLOW")
        or os.listdir not in os.supports_fd
        or any(operation not in os.supports_dir_fd for operation in required)
        or os.stat not in os.supports_follow_symlinks):
    raise SystemExit(3)

directory_flags = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW
if hasattr(os, "O_CLOEXEC"):
    directory_flags |= os.O_CLOEXEC

def mountpoints():
    result = set()
    try:
        with open("/proc/self/mountinfo", encoding="utf-8") as handle:
            for line in handle:
                fields = line.split()
                if len(fields) < 5:
                    raise RuntimeError("malformed_mountinfo")
                value = re.sub(
                    r"\\([0-7]{3})",
                    lambda match: chr(int(match.group(1), 8)),
                    fields[4],
                )
                result.add(os.path.abspath(value))
        return result
    except FileNotFoundError:
        process = subprocess.run(
            ["mount"], capture_output=True, text=True, timeout=5,
        )
        if process.returncode:
            raise RuntimeError("mount_table_unavailable")
        for line in process.stdout.splitlines():
            match = re.fullmatch(r".+ on (/.*?) \([^()\r\n]+\)", line)
            if not match or os.path.normpath(match.group(1)) != match.group(1):
                raise RuntimeError("malformed_mount_table")
            result.add(os.path.abspath(match.group(1)))
        if not result or "/" not in result:
            raise RuntimeError("empty_or_incomplete_mount_table")
        return result

def identity(value):
    return [value.st_dev, value.st_ino, value.st_mode, value.st_uid]

def row(relative, value, path=None, removing=False):
    accepted = None
    if path is not None and stat.S_ISLNK(value.st_mode):
        resolved = os.path.realpath(path)
        external = resolved != isolated and not resolved.startswith(isolated.rstrip(os.sep) + os.sep)
        # Both descriptor admission snapshots validate every target. Once
        # removal begins, our own earlier unlink may leave an admitted internal
        # file link dangling; unlink that link without following its target.
        if external or not removing:
            try:
                target = os.stat(resolved)
            except OSError as exc:
                raise RuntimeError("external_or_protected_symlink") from exc
            if not stat.S_ISREG(target.st_mode):
                raise RuntimeError("external_or_protected_symlink")
        if external:
            accepted = [
                relative, os.readlink(path), resolved, target.st_dev,
                target.st_ino, target.st_mode, target.st_uid, target.st_size,
            ]
    return [
        relative, value.st_dev, value.st_ino, value.st_mode, value.st_uid,
        value.st_size, getattr(value, "st_blocks", 0), accepted,
    ]

def protected_snapshot(paths):
    return {
        path: (identity(os.lstat(path)) if os.path.lexists(path) else None)
        for path in paths
    }

def opened_directory(parent_fd, name):
    before = os.stat(name, dir_fd=parent_fd, follow_symlinks=False)
    descriptor = os.open(name, directory_flags, dir_fd=parent_fd)
    after = os.fstat(descriptor)
    if identity(before) != identity(after):
        os.close(descriptor)
        raise RuntimeError("directory_identity_changed")
    return descriptor, after

def descriptor_tree(root_fd):
    mounts = mountpoints()
    root = os.fstat(root_fd)
    if (not stat.S_ISDIR(root.st_mode) or stat.S_ISLNK(root.st_mode)
            or root.st_uid != uid):
        raise RuntimeError("invalid_isolated_root")
    root_dev = root.st_dev
    rows = [row("", root, isolated)]

    def walk(directory_fd, relative):
        try:
            names = sorted(os.listdir(directory_fd))
        except OSError as exc:
            raise RuntimeError("unreadable_entry") from exc
        for name in names:
            child_rel = os.path.join(relative, name) if relative else name
            child_path = os.path.join(isolated, child_rel)
            value = os.stat(name, dir_fd=directory_fd, follow_symlinks=False)
            if value.st_uid != uid:
                raise RuntimeError("non_owned_entry")
            if value.st_dev != root_dev:
                raise RuntimeError("cross_device_entry")
            if child_path in mounts:
                raise RuntimeError("nested_mount")
            rows.append(row(child_rel, value, child_path))
            if len(rows) > cap:
                raise RuntimeError("entry_cap")
            if stat.S_ISDIR(value.st_mode) and not stat.S_ISLNK(value.st_mode):
                child_fd, opened = opened_directory(directory_fd, name)
                try:
                    if row(child_rel, opened, child_path) != row(child_rel, value, child_path):
                        raise RuntimeError("directory_identity_changed")
                    walk(child_fd, child_rel)
                finally:
                    os.close(child_fd)

    walk(root_fd, "")
    return sorted(rows)

def remove_tree(root_fd, expected_rows):
    expected = {item[0]: item for item in expected_rows}

    def direct_children(relative):
        prefix = relative + os.sep if relative else ""
        return {
            path[len(prefix):]
            for path in expected
            if path.startswith(prefix)
            and path != relative
            and os.sep not in path[len(prefix):]
        }

    def remove_children(directory_fd, relative):
        names = set(os.listdir(directory_fd))
        if names != direct_children(relative):
            raise RuntimeError("entry_set_changed")
        for name in sorted(names):
            child_rel = os.path.join(relative, name) if relative else name
            child_path = os.path.join(isolated, child_rel)
            before = os.stat(name, dir_fd=directory_fd, follow_symlinks=False)
            if row(child_rel, before, child_path, removing=True) != expected[child_rel]:
                raise RuntimeError("entry_identity_changed")
            if stat.S_ISDIR(before.st_mode) and not stat.S_ISLNK(before.st_mode):
                child_fd, opened = opened_directory(directory_fd, name)
                try:
                    if row(child_rel, opened, child_path) != expected[child_rel]:
                        raise RuntimeError("entry_identity_changed")
                    remove_children(child_fd, child_rel)
                    current = os.stat(
                        name, dir_fd=directory_fd, follow_symlinks=False,
                    )
                    if identity(current) != identity(opened):
                        raise RuntimeError("entry_identity_changed")
                    os.rmdir(name, dir_fd=directory_fd)
                finally:
                    os.close(child_fd)
            else:
                os.unlink(name, dir_fd=directory_fd)
        if os.listdir(directory_fd):
            raise RuntimeError("entry_residual")

    remove_children(root_fd, "")

with open(snapshot_path, encoding="utf-8") as handle:
    expected = json.load(handle)
if set(expected) != {"tree", "protected"}:
    raise SystemExit(4)
if (os.path.dirname(isolation_dir) != containing
        or os.path.dirname(isolated) != isolation_dir
        or not os.path.basename(isolation_dir).startswith(
            ".workspace-cleanup-isolate."
        )
        or os.path.basename(candidate) not in ("node_modules", ".venv")
        or os.path.basename(isolated) != os.path.basename(candidate)
        or os.path.lexists(candidate)):
    raise SystemExit(5)

containing_fd = isolation_fd = isolated_fd = None
try:
    containing_fd = os.open(containing, directory_flags)
    if identity(os.fstat(containing_fd)) != identity(os.lstat(containing)):
        raise RuntimeError("containing_identity_changed")
    isolation_fd, isolation_value = opened_directory(
        containing_fd, os.path.basename(isolation_dir),
    )
    if (isolation_value.st_uid != uid
            or stat.S_IMODE(isolation_value.st_mode) != 0o700):
        raise RuntimeError("invalid_isolation_directory")
    isolated_fd, isolated_value = opened_directory(
        isolation_fd, os.path.basename(isolated),
    )
    root_rows = [item for item in expected["tree"] if item[0] == ""]
    if len(root_rows) != 1 or row("", isolated_value, isolated) != root_rows[0]:
        raise RuntimeError("isolated_root_changed")
    if isolation_value.st_dev != isolated_value.st_dev:
        raise RuntimeError("isolation_device_changed")
    if protected_snapshot(expected["protected"]) != expected["protected"]:
        raise RuntimeError("protected_identity_changed")
    first = descriptor_tree(isolated_fd)
    second = descriptor_tree(isolated_fd)
    if first != second or first != expected["tree"]:
        raise RuntimeError("isolated_tree_changed")
    if (os.path.lexists(candidate)
            or identity(os.lstat(isolation_dir)) != identity(isolation_value)
            or identity(os.lstat(isolated)) != identity(isolated_value)
            or protected_snapshot(expected["protected"]) != expected["protected"]):
        raise RuntimeError("action_boundary_changed")

    # Both descriptor walks can be expensive. Check again with the FDs held.
    try:
        idle_rc = owner_idle(Path(started).with_name("owner-delete.native.json"))
    except Exception as exc:
        # The capture itself may be absent. Carry the failure across restoration
        # without setting evidence-failed yet (that would prevent the move back).
        print(json.dumps({"kind": "owner_delete_evidence_failure", "error": type(exc).__name__,
                          "errno": getattr(exc, "errno", None), "cause": str(exc)}), file=sys.stderr)
        raise SystemExit(23)
    if idle_rc:
        raise SystemExit(idle_rc)
    if (os.path.lexists(candidate)
            or identity(os.lstat(isolation_dir)) != identity(isolation_value)
            or identity(os.lstat(isolated)) != identity(isolated_value)
            or protected_snapshot(expected["protected"]) != expected["protected"]):
        raise RuntimeError("action_boundary_changed")
    started_fd = os.open(
        started, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600,
    )
    try:
        os.write(started_fd, b"descriptor-rooted-delete-started\n")
    finally:
        os.close(started_fd)

    remove_tree(isolated_fd, expected["tree"])
    current = os.stat(
        os.path.basename(isolated),
        dir_fd=isolation_fd,
        follow_symlinks=False,
    )
    if identity(current) != identity(isolated_value):
        raise RuntimeError("isolated_root_changed")
    os.rmdir(os.path.basename(isolated), dir_fd=isolation_fd)
    if os.path.lexists(candidate):
        raise RuntimeError("candidate_recreated")
    if protected_snapshot(expected["protected"]) != expected["protected"]:
        raise RuntimeError("protected_identity_changed")
    current_isolation = os.stat(
        os.path.basename(isolation_dir),
        dir_fd=containing_fd,
        follow_symlinks=False,
    )
    if identity(current_isolation) != identity(isolation_value):
        raise RuntimeError("isolation_identity_changed")
    if os.listdir(isolation_fd):
        raise RuntimeError("isolation_residual")
    os.rmdir(os.path.basename(isolation_dir), dir_fd=containing_fd)
except (OSError, RuntimeError, ValueError, KeyError, TypeError) as exc:
    print(json.dumps({"kind": "cleanup_descriptor_failure", "error": type(exc).__name__,
                      "errno": getattr(exc, "errno", None), "cause": str(exc)},
                     sort_keys=True), file=sys.stderr)
    raise SystemExit(6)
finally:
    for descriptor in (isolated_fd, isolation_fd, containing_fd):
        if descriptor is not None:
            os.close(descriptor)
PY
}

_wc_restore_isolated_cache() {
  [ -n "${WC_ISOLATED_CANDIDATE:-}" ] || return 1
  [ -n "${WC_ISOLATION_DIR:-}" ] || return 1
  if [ -e "$WC_ISOLATED_CANDIDATE" ] || [ -L "$WC_ISOLATED_CANDIDATE" ]; then
    if [ -e "$CANDIDATE" ] || [ -L "$CANDIDATE" ]; then
      return 1
    fi
    _wc_native "$WC_TMP/restore-mv.json" mv -- "$WC_ISOLATED_CANDIDATE" "$CANDIDATE" || return 1
  fi
  if [ -e "$WC_ISOLATION_DIR" ] || [ -L "$WC_ISOLATION_DIR" ]; then
    _wc_native "$WC_TMP/restore-rmdir.json" rmdir -- "$WC_ISOLATION_DIR" || return 1
  fi
  return 0
}

_wc_isolate_cache() {
  WC_CACHE_ISOLATED=""; WC_ISOLATION_CREATED=""; export WC_CACHE_ISOLATED WC_ISOLATION_CREATED
  if ! WC_ISOLATION_DIR="$(_wc_native "$WC_TMP/isolation-mktemp.json" \
        mktemp -d "$CONTAINING/.workspace-cleanup-isolate.XXXXXX")"; then
    return 1
  fi
  WC_ISOLATION_CREATED=1; export WC_ISOLATION_CREATED
  WC_ISOLATED_CANDIDATE="$WC_ISOLATION_DIR/$(basename "$CANDIDATE")"
  export WC_ISOLATION_DIR WC_ISOLATED_CANDIDATE
  _wc_native "$WC_TMP/isolation-directory-identity.json" python3 -c \
    'import json,os,sys; s=os.lstat(sys.argv[1]); print(json.dumps([s.st_dev,s.st_ino,s.st_mode,s.st_uid]))' \
    "$WC_ISOLATION_DIR" >/dev/null || return 1
  if ! _wc_native "$WC_TMP/isolation-mv.json" mv -- "$CANDIDATE" "$WC_ISOLATED_CANDIDATE"; then
    _wc_native "$WC_TMP/isolation-rmdir.json" rmdir -- "$WC_ISOLATION_DIR" || return 1
    return 1
  fi
  WC_CACHE_ISOLATED=1; export WC_CACHE_ISOLATED
  _wc_validate_isolated_cache
}

_wc_verify_post_action() {
  _wc_native "$WC_TMP/post-action.native.json" python3 "$_WC_SAFETY_HELPER" post-action "$CANDIDATE" "$WC_TMP/tree-boundary.json" \
    "${WC_ISOLATED_CANDIDATE:-}" "${WC_ISOLATION_DIR:-}" >/dev/null
}

_wc_git_preserved() {
  _wc_native "$WC_TMP/preserved-${WC_GATE_PHASE}.json" python3 "$_WC_SAFETY_HELPER" preserved "$CONTAINING" "$PRIMARY" "$TASK" >/dev/null
}

_wc_owner_reason() {
  case "$1" in
    20) WC_GATE_REASON=owner_live_session ;;
    21) WC_GATE_REASON=owner_nonterminal_job ;;
    *) WC_GATE_REASON=owner_idle_unknown ;;
  esac
}

_wc_owner_idle() {
  local rc=0
  python3 "$_WC_RUNNER_SKILL_DIR/scripts/prepare_cleanup.py" owner-idle \
    --output "$WC_TMP/owner-$1.native.json" || rc=$?
  case "$rc" in
    0) return 0 ;;
    20|21|22) _wc_owner_reason "$rc" ;;
    *) WC_NATIVE_UNCERTAIN=1; WC_GATE_REASON=owner_idle_unknown ;;
  esac
  return 1
}

_wc_scan_job() {
  local nonce title rationale scan_script payload submit_json wait_json
  local job_id show_json output_json started_epoch
  [ -n "${ACTING_TASK:-}" ] && [ -n "${SESSION_ID:-}" ] || return 1
  [ -n "$_WC_SCAN_HELPER" ] && [ -f "$_WC_SCAN_HELPER" ] || return 1
  nonce="wc-${ACTING_TASK}-$$-${RANDOM:-0}"
  title="Workspace cleanup path-use scan $nonce"
  rationale="Host-visible read-only workspace cleanup scan for task $ACTING_TASK session $SESSION_ID nonce $nonce"
  scan_script="$(python3 -c 'import shlex,sys; print("exec "+shlex.join(sys.argv[1:]))' \
    python3 "$_WC_SCAN_HELPER" --target "$CANDIDATE" \
    --containing-worktree "$CONTAINING" --json)" || return 1
  payload="$WC_TMP/scan-job-$nonce.json"
  export title rationale scan_script nonce
  if ! python3 -c 'import json,os,sys
json.dump({"task_id":os.environ["ACTING_TASK"],"session_id":os.environ["SESSION_ID"],"title":os.environ["title"],"rationale":os.environ["rationale"],"script":os.environ["scan_script"]+"\n","interpreter":"bash","review_required":False,"persistent":False,"max_runtime_seconds":20},open(sys.argv[1],"w"),sort_keys=True)' "$payload"; then
    return 1
  fi
  started_epoch="$(date -u +%s)" || return 1
  submit_json="$WC_TMP/scan-submit-$nonce.json"
  if ! _wc_native "$submit_json.native.json" happyranch jobs submit --org "$ORG" --from-file "$payload" --json > "$submit_json" 2>/dev/null; then
    return 1
  fi
  job_id="$(python3 -c 'import json,os,re,sys
d=json.load(open(sys.argv[1])); required={"id","status","created_at","started_at","cwd_resolved","timeout_seconds","events_url","authentication"}
if not isinstance(d,dict) or set(d)!=required or d.get("status")!="running": raise SystemExit(1)
auth=d.get("authentication")
if auth!={"task_id":os.environ["ACTING_TASK"],"session_id":os.environ["SESSION_ID"]}: raise SystemExit(1)
job=d.get("id")
if not isinstance(job,str) or re.fullmatch(r"JOB-[0-9]+",job) is None: raise SystemExit(1)
if d.get("cwd_resolved")!=os.path.realpath(os.environ["WORKSPACE"]): raise SystemExit(1)
print(job)' "$submit_json")"
  [ -n "$job_id" ] || return 1
  wait_json="$WC_TMP/scan-wait-$nonce.json"
  if ! _wc_native "$wait_json.native.json" happyranch jobs wait "$job_id" --timeout-seconds 30 --task-id "$ACTING_TASK" \
        --session-id "$SESSION_ID" --org "$ORG" > "$wait_json" 2>/dev/null; then
    return 1
  fi
  if ! python3 -c 'import json,sys
d=json.load(open(sys.argv[1])); raise SystemExit(0 if d in ({"status":"completed","timed_out":False},{"status":"failed","timed_out":False}) else 1)' "$wait_json"; then
    return 1
  fi
  show_json="$WC_TMP/scan-show-$nonce.json"
  output_json="$WC_TMP/scan-output-$nonce.json"
  _wc_native "$show_json.native.json" happyranch jobs show "$job_id" --org "$ORG" --json \
    --task-id "$ACTING_TASK" --session-id "$SESSION_ID" > "$show_json" 2>/dev/null || return 1
  _wc_native "$output_json.native.json" happyranch jobs output "$job_id" --stream both --max-bytes 1048576 \
    --org "$ORG" --json --task-id "$ACTING_TASK" --session-id "$SESSION_ID" \
    > "$output_json" 2>/dev/null || return 1
  export job_id started_epoch
  if ! cmp -s "$show_json" "$output_json" || ! python3 - "$show_json" "$_WC_RUNNER_SKILL_DIR/scripts/darwin_process.py" "$wait_json" <<'PY'
import datetime, json, os, re, sys, time

receipt = json.load(open(sys.argv[1]))
if not isinstance(receipt, dict) or set(receipt) != {"authentication", "job", "output"}:
    raise SystemExit(1)
if receipt["authentication"] != {
    "task_id": os.environ["ACTING_TASK"],
    "session_id": os.environ["SESSION_ID"],
}:
    raise SystemExit(1)
job = receipt["job"]
job_keys = {
    "id", "task_id", "agent_name", "title", "rationale", "script_text",
    "interpreter", "cwd_hint", "cwd_resolved", "status", "exit_code",
    "reason", "duration_ms", "created_at", "started_at", "finished_at",
}
if not isinstance(job, dict) or set(job) != job_keys or job["status"] != json.load(open(sys.argv[3]))["status"]:
    raise SystemExit(1)
if job != job | {
    "id": os.environ["job_id"],
    "task_id": os.environ["ACTING_TASK"],
    "agent_name": os.environ["AGENT"],
    "title": os.environ["title"],
    "rationale": os.environ["rationale"],
    "script_text": os.environ["scan_script"] + "\n",
    "interpreter": "bash",
    "cwd_hint": None,
    "cwd_resolved": os.path.realpath(os.environ["WORKSPACE"]),
}:
    raise SystemExit(1)
if isinstance(job["duration_ms"], bool) or not isinstance(job["duration_ms"], int) or job["duration_ms"] < 0:
    raise SystemExit(1)
def instant(value):
    if not isinstance(value, str):
        raise SystemExit(1)
    parsed = datetime.datetime.fromisoformat(value.replace("Z", "+00:00"))
    if parsed.tzinfo is None:
        raise SystemExit(1)
    return parsed.timestamp()
created, started, finished = map(instant, (job["created_at"], job["started_at"], job["finished_at"]))
submitted = float(os.environ["started_epoch"])
observed = time.time()
if created < submitted - 2 or finished > observed + 2 or not created <= started <= finished:
    raise SystemExit(1)
output = receipt["output"]
output_keys = {"stdout", "stderr", "truncated_stdout", "truncated_stderr", "total_stdout_bytes", "total_stderr_bytes"}
if not isinstance(output, dict) or set(output) != output_keys:
    raise SystemExit(1)
if not isinstance(output["stdout"], str) or not isinstance(output["stderr"], str):
    raise SystemExit(1)
if output["truncated_stdout"] is not False or output["truncated_stderr"] is not False or output["stderr"] != "":
    raise SystemExit(1)
if output["total_stdout_bytes"] != len(output["stdout"].encode()) or output["total_stderr_bytes"] != 0:
    raise SystemExit(1)
# A verified timeout with no output is inconclusive. Never accept a hit,
# a truncated stream or malformed data as a negative observation.
timeout = job["status"] == "failed" and job["reason"] == "timeout"
if timeout and not output["stdout"]:
    raise SystemExit(0)
if not timeout and (job["status"] != "completed" or job["reason"] is not None):
    raise SystemExit(1)
def unique(pairs):
    if len(dict(pairs)) != len(pairs):
        raise ValueError("duplicate scanner key")
    return dict(pairs)
scan = json.loads(output["stdout"], object_pairs_hook=unique)
if (not isinstance(scan, dict) or scan.get("target") != os.path.realpath(os.environ["CANDIDATE"])
        or scan.get("hits") != [] or scan.get("state") == "blocked"):
    raise SystemExit(1)
if (scan.get("state") == "unknown" and (timeout or (type(job["exit_code"]) is int and job["exit_code"] == 2))
        and set(scan) == {"state", "target", "hits", "reasons", "coverage", "exempt", "cycles"}
        and isinstance(scan["coverage"], dict) and isinstance(scan["reasons"], list)
        and isinstance(scan["cycles"], list) and isinstance(scan["exempt"], list)):
    raise SystemExit(0)
if timeout or type(job["exit_code"]) is not int or job["exit_code"] != 0:
    raise SystemExit(1)
if sys.platform == "darwin":
    import importlib.util
    spec = importlib.util.spec_from_file_location("darwin_process", sys.argv[2])
    native = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = native
    from pathlib import Path
    exec(compile(Path(sys.argv[2]).read_bytes(), sys.argv[2], "exec"), native.__dict__)
    native.validate_clear_scan(scan, os.environ["CANDIDATE"], os.environ["CONTAINING"])
    raise SystemExit(0)
if not isinstance(scan, dict) or set(scan) != {"state", "target", "hits", "reasons", "coverage", "exempt", "cycles"}:
    raise SystemExit(1)
if scan["state"] != "clear_observation" or scan["target"] != os.path.realpath(os.environ["CANDIDATE"]):
    raise SystemExit(1)
if scan["hits"] != [] or scan["reasons"] != [] or not isinstance(scan["exempt"], list) or not isinstance(scan["cycles"], list):
    raise SystemExit(1)
coverage = scan["coverage"]
coverage_keys = {
    "agent_uid", "self_pid", "target_dev_ino", "containing_worktree",
    "containing_worktree_dev_ino", "target_present", "containing_worktree_present",
    "total_pids", "same_user", "root", "other_user", "exempt", "scanned",
    "exited", "unreadable_same_user", "unreadable_unknown_uid",
    "identity_read_errors", "role_mismatch", "denied", "vanished", "errors",
    "truncated", "maps_truncated", "fd_truncated", "threads_truncated",
    "new_pids_after", "reused_pids", "mnt_ns_differs",
    "mnt_ns_path_unverified", "host_context", "enum_passes",
}
if not isinstance(coverage, dict) or set(coverage) != coverage_keys:
    raise SystemExit(1)
if isinstance(coverage["agent_uid"], bool) or not isinstance(coverage["agent_uid"], int):
    raise SystemExit(1)
if not isinstance(coverage["self_pid"], str) or not coverage["self_pid"].isdigit():
    raise SystemExit(1)
target_stat = os.stat(os.environ["CANDIDATE"])
if coverage["target_present"] is not True or coverage["target_dev_ino"] != [target_stat.st_dev, target_stat.st_ino]:
    raise SystemExit(1)
is_cache = os.path.basename(os.environ["CANDIDATE"]) in ("node_modules", ".venv")
if is_cache:
    containing_stat = os.stat(os.environ["CONTAINING"])
    if coverage["containing_worktree"] != os.path.realpath(os.environ["CONTAINING"]):
        raise SystemExit(1)
    if coverage["containing_worktree_present"] is not True or coverage["containing_worktree_dev_ino"] != [containing_stat.st_dev, containing_stat.st_ino]:
        raise SystemExit(1)
else:
    if coverage["containing_worktree"] is not None or coverage["containing_worktree_dev_ino"] is not None or coverage["containing_worktree_present"] is not False:
        raise SystemExit(1)
counters = coverage_keys - {"self_pid", "target_dev_ino", "containing_worktree", "containing_worktree_dev_ino", "target_present", "containing_worktree_present", "host_context"}
for key in counters:
    if isinstance(coverage[key], bool) or not isinstance(coverage[key], int) or coverage[key] < 0:
        raise SystemExit(1)
if coverage["enum_passes"] < 1:
    raise SystemExit(1)
for key in ("unreadable_same_user", "unreadable_unknown_uid", "identity_read_errors", "denied", "errors", "truncated", "maps_truncated", "fd_truncated", "threads_truncated", "reused_pids", "mnt_ns_path_unverified"):
    if coverage[key] != 0:
        raise SystemExit(1)
host = coverage["host_context"]
host_keys = {"pid1_comm", "pid_ns_agree", "mnt_agree", "proc_mounts", "stacked", "mountinfo", "pid1_ns_readable", "ok"}
if not isinstance(host, dict) or set(host) != host_keys or host["ok"] is not True or host["stacked"] is not False:
    raise SystemExit(1)
if host["pid1_comm"] not in ("systemd", "init") or not isinstance(host["proc_mounts"], int) or host["proc_mounts"] != 1:
    raise SystemExit(1)
for key in ("pid_ns_agree", "mnt_agree", "stacked", "pid1_ns_readable", "ok"):
    if not isinstance(host[key], bool):
        raise SystemExit(1)
if not isinstance(host["mountinfo"], str):
    raise SystemExit(1)
for row in scan["exempt"]:
    if not isinstance(row, dict) or set(row) != {"pid", "role", "basis", "exe", "comm", "unit", "gaps"}:
        raise SystemExit(1)
    if not isinstance(row["pid"], str) or not row["pid"].isdigit() or row["basis"] != "name_and_cgroup_role" or not isinstance(row["gaps"], list):
        raise SystemExit(1)
for row in scan["cycles"]:
    if not isinstance(row, dict) or set(row) != {"phase", "pass", "new"} or row["phase"] != "enumerate_pass":
        raise SystemExit(1)
    if any(isinstance(row[key], bool) or not isinstance(row[key], int) or row[key] < 0 for key in ("pass", "new")):
        raise SystemExit(1)
PY
  then
    _wc_refuse "scan_receipt_mismatch" >/dev/null
    return 1
  fi
  return 0
}

_wc_measure_path() {
  python3 -c 'import json,os,sys
p=sys.argv[1]; apparent=allocated=0
def add(q):
    global apparent,allocated
    st=os.lstat(q); apparent+=st.st_size; allocated+=getattr(st,"st_blocks",0)*512
add(p)
def failed(exc): raise exc
for root,dirs,files in os.walk(p,followlinks=False,onerror=failed):
    for name in dirs+files:
        q=os.path.join(root,name)
        try: add(q)
        except OSError: raise SystemExit(2)
v=os.statvfs(os.path.dirname(p)); print(json.dumps({"apparent":apparent,"allocated":allocated,"fs_free":v.f_bavail*v.f_frsize},sort_keys=True))' "$1"
}

_wc_source_digest() {
  python3 -c 'import hashlib,os,stat,subprocess,sys
root=sys.argv[1]
p=subprocess.run(["git","-C",root,"ls-files","-co","--exclude-standard","-z"],capture_output=True)
if p.returncode: raise SystemExit(2)
h=hashlib.sha256()
for raw in sorted(x for x in p.stdout.split(b"\0") if x):
    rel=os.fsdecode(raw); path=os.path.join(root,rel); st=os.lstat(path)
    h.update(raw+b"\0"+str(st.st_mode).encode()+b"\0")
    if stat.S_ISLNK(st.st_mode): h.update(os.fsencode(os.readlink(path)))
    elif stat.S_ISREG(st.st_mode):
        with open(path,"rb") as fh:
            for chunk in iter(lambda:fh.read(1024*1024),b""): h.update(chunk)
    else: raise SystemExit(3)
    h.update(b"\0")
print(h.hexdigest())' "$1"
}

_wc_removed_receipt() {
  export WC_DECISION="$1" WC_BEFORE="$2"
  python3 -c 'import json,os
b=json.loads(os.environ["WC_BEFORE"]); v=os.statvfs(os.path.dirname(os.environ["CANDIDATE"])); after=v.f_bavail*v.f_frsize
print(json.dumps({"decision":os.environ["WC_DECISION"],"path":os.environ["CANDIDATE"],"apparent_bytes_before":b["apparent"],"allocated_bytes_before":b["allocated"],"apparent_bytes_after":0,"allocated_bytes_after":0,"filesystem_free_before":b["fs_free"],"filesystem_free_after":after,"filesystem_free_delta":after-b["fs_free"]},sort_keys=True))'
}

_wc_anomaly_receipt() {
  export WC_ANOMALY="$1" WC_BEFORE="$2" WC_ANOMALY_DECISION="${3:-removed_with_anomaly}"
  python3 -c 'import json,os,stat
b=json.loads(os.environ["WC_BEFORE"]); original=os.environ["CANDIDATE"]
isolated=os.environ.get("WC_ISOLATED_CANDIDATE",""); isolation=os.environ.get("WC_ISOLATION_DIR","")
def measure(path,exclude=""):
 result={"path":path,"exists":None,"identity":None,"apparent_bytes":None,"allocated_bytes":None,"measurement_error":None}
 if not path:
  if os.path.basename(original) not in ("node_modules",".venv"):
   result.update(exists=False,apparent_bytes=0,allocated_bytes=0)
  else: result["measurement_error"]="isolation_path_unavailable"
  return result
 apparent=allocated=0
 try:
  try: initial=os.lstat(path)
  except FileNotFoundError:
   parent=os.path.dirname(path)
   while not os.path.exists(parent): parent=os.path.dirname(parent)
   if os.path.basename(path) in os.listdir(parent): raise OSError("absence_unverified")
   result.update(exists=False,apparent_bytes=0,allocated_bytes=0)
   return result
  result["identity"]=[initial.st_dev,initial.st_ino,initial.st_mode,initial.st_uid]
  def add(q):
   nonlocal apparent,allocated
   value=os.lstat(q); apparent+=value.st_size; allocated+=getattr(value,"st_blocks",0)*512
  add(path); value=os.lstat(path); result["exists"]=True
  if stat.S_ISDIR(value.st_mode) and not stat.S_ISLNK(value.st_mode):
   def failed(exc): raise exc
   for root,dirs,files in os.walk(path,followlinks=False,onerror=failed):
    children=[]
    for name in dirs+files:
     q=os.path.join(root,name)
     if exclude and (q==exclude or q.startswith(exclude.rstrip(os.sep)+os.sep)): continue
     children.append(q)
    if exclude:
     dirs[:]=[name for name in dirs if os.path.join(root,name)!=exclude]
    for q in children: add(q)
  result["apparent_bytes"]=apparent; result["allocated_bytes"]=allocated
 except OSError as exc:
  result["apparent_bytes"]=None; result["allocated_bytes"]=None
  result["measurement_error"]=type(exc).__name__
 return result
locations={"original":measure(original),"isolated_candidate":measure(isolated),"isolation_directory_residue":measure(isolation,isolated)}
errors=[name+":"+value["measurement_error"] for name,value in locations.items() if value["measurement_error"]]
apparent=None if errors else sum(value["apparent_bytes"] for value in locations.values())
allocated=None if errors else sum(value["allocated_bytes"] for value in locations.values())
try:
 v=os.statvfs(os.path.dirname(original)); after=v.f_bavail*v.f_frsize; delta=after-b["fs_free"]
except OSError as exc:
 after=b["fs_free"]; delta=0; errors.append("filesystem_free:"+type(exc).__name__)
print(json.dumps({"decision":os.environ["WC_ANOMALY_DECISION"],"anomaly":os.environ["WC_ANOMALY"],"path":original,"apparent_bytes_before":b["apparent"],"allocated_bytes_before":b["allocated"],"apparent_bytes_after":apparent,"allocated_bytes_after":allocated,"residual_locations":locations,"measurement_error":";".join(errors) if errors else None,"filesystem_free_before":b["fs_free"],"filesystem_free_after":after,"filesystem_free_delta":delta},sort_keys=True))'
}

_wc_action_failure() {
  local reason="$1" before="$2"
  if [ -n "${WC_DELETE_STARTED:-}" ] && [ -e "$WC_DELETE_STARTED" ]; then
    _wc_anomaly_receipt "$reason" "$before"
    return 3
  fi
  _wc_refuse "$reason"
}

_wc_cache_is_gitignored() {
  local rel tracked status
  rel="$(python3 -c 'import os,sys
r=os.path.relpath(os.path.abspath(sys.argv[1]),os.path.abspath(sys.argv[2]))
if r==".." or r.startswith(".."+os.sep): raise SystemExit(1)
print(r)' "$CANDIDATE" "$CONTAINING")" || return 1
  tracked="$WC_TMP/cache-tracked"
  status="$WC_TMP/cache-status"
  git -C "$CONTAINING" check-ignore -q --no-index -- "$rel/" || return 1
  git -C "$CONTAINING" ls-files -z -- "$rel" > "$tracked" || return 1
  [ ! -s "$tracked" ] || return 1
  git -C "$CONTAINING" status --porcelain=v1 -z --untracked-files=all -- "$rel" \
    > "$status" || return 1
  [ ! -s "$status" ] || return 1
  return 0
}

_wc_run_gates() {
  local reason_prefix="${1:?reason prefix}"
  WC_GATE_PHASE="$reason_prefix"; export WC_GATE_PHASE
# eligibility-commands:begin
  # gate workspace-scope
  python3 -c 'import os,sys
c,k,p,w=map(os.path.abspath,sys.argv[1:5]); t=sys.argv[5]; repo_parent=os.path.join(w,"repos")
ok=(all(x==os.path.realpath(x) for x in (c,k,p,w)) and os.path.dirname(p)==repo_parent and os.path.basename(p) not in ("",".") and k==os.path.join(p,".claude","worktrees",t) and (c==k or (os.path.basename(c) in ("node_modules",".venv") and os.path.dirname(c)==k)))
raise SystemExit(0 if ok else 1)' "$CANDIDATE" "$CONTAINING" "$PRIMARY" "$WORKSPACE" "$TASK" || { WC_GATE_REASON="${reason_prefix}:workspace-scope"; export WC_GATE_REASON; return 1; }
  # gate canonical-shape
  python3 -c 'import os,sys; c=os.path.abspath(sys.argv[1]); w=os.path.abspath(sys.argv[2]); cr=os.path.realpath(c); wr=os.path.realpath(w); cache=os.path.basename(c) in ("node_modules",".venv"); immediate=os.path.dirname(c)==w; sys.exit(0 if c==cr and w==wr and (c==w or (cache and immediate and c!=w)) else 1)' "$CANDIDATE" "$CONTAINING" || { WC_GATE_REASON="${reason_prefix}:canonical-shape"; export WC_GATE_REASON; return 1; }
  # gate non-primary
  python3 -c 'import os,sys; sys.exit(0 if os.path.realpath(sys.argv[1])!=os.path.realpath(sys.argv[2]) else 1)' "$CONTAINING" "$PRIMARY" || { WC_GATE_REASON="${reason_prefix}:non-primary"; export WC_GATE_REASON; return 1; }
  # gate ownership
  python3 -c 'import json,os,sys; d=json.load(open(os.environ["TASK_JSON"])); sys.exit(0 if d.get("assigned_agent")==sys.argv[1] else 1)' "$AGENT" || { WC_GATE_REASON="${reason_prefix}:ownership"; export WC_GATE_REASON; return 1; }
  # gate filesystem-ownership
  python3 -c 'import os,sys; uid=os.getuid(); sys.exit(0 if os.stat(sys.argv[1],follow_symlinks=False).st_uid==uid and os.stat(sys.argv[2],follow_symlinks=False).st_uid==uid else 1)' "$CANDIDATE" "$CONTAINING" || { WC_GATE_REASON="${reason_prefix}:filesystem-ownership"; export WC_GATE_REASON; return 1; }
  # gate protected-task
  python3 -c 'import json,os,sys; d=json.load(open(os.environ["TASK_JSON"])); text=" ".join(str(d.get(k) or "") for k in ("output_summary","note")); sys.exit(1 if "worktree-deferred:" in text else 0)' || { WC_GATE_REASON="${reason_prefix}:protected-task"; export WC_GATE_REASON; return 1; }
  # gate retention-age
  python3 "$_WC_RUNNER_SKILL_DIR/scripts/prepare_cleanup.py" retention --task-json "$TASK_JSON" --floor-seconds "$AGE_SECONDS" || { WC_GATE_REASON="${reason_prefix}:retention-age"; export WC_GATE_REASON; return 1; }
  # gate not-symlink
  python3 -c 'import os,pathlib,sys; p=pathlib.Path(os.path.abspath(sys.argv[1])); w=os.path.abspath(sys.argv[2]).rstrip("/"); anc=[str(p)]+[str(p.parents[i]) for i in range(len(p.parents))]; ins=[a for a in anc if a==w or a.startswith(w+"/")]; sys.exit(0 if all(not os.path.islink(a) for a in ins) else 1)' "$CANDIDATE" "$WORKSPACE" || { WC_GATE_REASON="${reason_prefix}:not-symlink"; export WC_GATE_REASON; return 1; }
  # gate same-filesystem
  python3 -c 'import os,sys; sys.exit(0 if os.stat(sys.argv[1]).st_dev==os.stat(sys.argv[2]).st_dev else 1)' "$CANDIDATE" "$PRIMARY" || { WC_GATE_REASON="${reason_prefix}:same-filesystem"; export WC_GATE_REASON; return 1; }
  # gate cache-immediate-parent-manifest
  if _wc_is_cache; then
    test -f "$(dirname "$CANDIDATE")/package-lock.json" || test -f "$(dirname "$CANDIDATE")/pnpm-lock.yaml" || test -f "$(dirname "$CANDIDATE")/yarn.lock" || test -f "$(dirname "$CANDIDATE")/uv.lock" || test -f "$(dirname "$CANDIDATE")/poetry.lock" || test -f "$(dirname "$CANDIDATE")/requirements.txt" || { WC_GATE_REASON="${reason_prefix}:cache-immediate-parent-manifest"; export WC_GATE_REASON; return 1; }
  fi
  if [ "$reason_prefix" = "gate" ]; then
    # The first authoritative peer/history join follows only the cheap,
    # candidate-local gates and still precedes every expensive gate.
    if ! _wc_join; then return 2; fi
  fi
  # gate registration
  python3 -c 'import os,subprocess,sys
primary,want,task=sys.argv[1:]
p=subprocess.run(["git","-C",primary,"worktree","list","--porcelain"],capture_output=True,text=True)
if p.returncode: raise SystemExit(1)
blocks=[]
for raw in p.stdout.strip().split("\n\n"):
 d={}
 for line in raw.splitlines():
  key,_,value=line.partition(" "); d.setdefault(key,[]).append(value)
 blocks.append(d)
matches=[d for d in blocks if len(d.get("worktree",[]))==1 and os.path.realpath(d["worktree"][0])==want]
if len(matches)!=1 or matches[0].get("branch")!=["refs/heads/task/"+task]: raise SystemExit(1)
def common(path):
 q=subprocess.run(["git","-C",path,"rev-parse","--git-common-dir"],capture_output=True,text=True)
 if q.returncode or len(q.stdout.splitlines())!=1: raise SystemExit(1)
 value=q.stdout.strip(); return os.path.realpath(value if os.path.isabs(value) else os.path.join(path,value))
raise SystemExit(0 if common(primary)==common(want) else 1)' "$PRIMARY" "$CONTAINING" "$TASK" || { WC_GATE_REASON="${reason_prefix}:registration"; export WC_GATE_REASON; return 1; }
  # gate clean
  if ! _wc_is_cache; then
    python3 -c 'import subprocess,sys; p=subprocess.run(["git","-C",sys.argv[1],"status","--porcelain"],capture_output=True,text=True); sys.exit(1 if p.returncode or p.stdout else 0)' "$CONTAINING" || { WC_GATE_REASON="${reason_prefix}:clean"; export WC_GATE_REASON; return 1; }
  fi
  # gate cache-gitignored-and-untracked
  if _wc_is_cache; then
    if ! _wc_cache_is_gitignored; then
      WC_GATE_REASON="cache_not_gitignored"; export WC_GATE_REASON
      return 1
    fi
  fi
  # gate durable-preservation-and-pr
  _wc_git_preserved || { WC_GATE_REASON="${reason_prefix}:durable-preservation-and-pr"; export WC_GATE_REASON; return 1; }
  # gate current-use-scan
  _wc_scan_job || { WC_GATE_REASON="${reason_prefix}:current-use-scan"; export WC_GATE_REASON; return 1; }
  # gate owner-idle
  _wc_owner_idle "$reason_prefix" || return 1
  # gate recursive-boundary
  _wc_snapshot_tree || { WC_GATE_REASON="${reason_prefix}:recursive-boundary"; export WC_GATE_REASON; return 1; }
# eligibility-commands:end
  return 0
}

_wc_join() {
  # R6.5 reads the authoritative same-owner task set through complete keyset
  # pages. R7 independently reads the filtered trigger audit through complete
  # keyset pages. The first call follows the cheap candidate-local gates; the
  # second remains immediately before the full pre-action gate pass.
  WC_JOIN_NUMBER=$((${WC_JOIN_NUMBER:-0}+1))
  local tasks="$WC_TMP/peer-tasks.json" trigger="$WC_TMP/trigger-audit.json"
  local ids="$WC_TMP/peer-ids.tsv" tid kind join_digest
  if ! _wc_census_read "$WC_TMP/peer-tasks-$WC_JOIN_NUMBER.native.json" "$tasks" happyranch tasks --org "$ORG" --agent "$AGENT" --limit 1000 \
        --all-pages --cleanup-census --json 2>/dev/null; then
    { _wc_refuse "peer_history_unavailable"; return 2; }
  fi
  if ! _wc_census_read "$WC_TMP/trigger-audit-$WC_JOIN_NUMBER.native.json" "$trigger" happyranch audit --org "$ORG" --agent "$AGENT" \
        --action workspace_cleanup_triggered --limit 1000 --all-pages --json \
        2>/dev/null; then
    { _wc_refuse "trigger_history_unavailable"; return 2; }
  fi
  if ! python3 -c 'import json,sys
tasks=json.load(open(sys.argv[1])); audit=json.load(open(sys.argv[2])); acting=sys.argv[3]; agent=sys.argv[4]
if not isinstance(tasks,list) or not isinstance(audit,list): raise SystemExit(2)
trigger_ids=[]
for row in audit:
    if not isinstance(row,dict) or row.get("action")!="workspace_cleanup_triggered" or row.get("agent")!=agent: raise SystemExit(3)
    tid=row.get("task_id")
    if not isinstance(tid,str) or not tid.startswith("TASK-"): raise SystemExit(3)
    trigger_ids.append(tid)
triggers=set(trigger_ids); seen=set()
manual="HAPPYRANCH SYSTEM WORKSPACE CLEANUP RUN (manual-dispatch)"; daemon="HAPPYRANCH SYSTEM WORKSPACE CLEANUP RUN (daemon-triggered)"
for row in tasks:
    if not isinstance(row,dict): raise SystemExit(4)
    tid=row.get("task_id"); first=row.get("cleanup_marker"); status=row.get("status"); owner=row.get("assigned_agent")
    if not isinstance(tid,str) or not isinstance(first,str) or not isinstance(status,str) or owner!=agent or tid in seen: raise SystemExit(4)
    seen.add(tid); triggered=tid in triggers
    if triggered and first!=daemon: raise SystemExit(5)
    if first==daemon and not triggered: raise SystemExit(5)
    if tid==acting or first not in (manual,daemon): continue
    kind=("nonterminal" if status not in ("completed","failed","cancelled","superseded") else ("scheduled" if triggered else "manual"))
    print(tid+"\t"+kind)
if any(t not in seen and t!=acting for t in triggers): raise SystemExit(6)' \
        "$tasks" "$trigger" "${ACTING_TASK:-}" "$AGENT" > "$ids"; then
    { _wc_refuse "peer_history_malformed_or_incomplete"; return 2; }
  fi
  local occ_terminal=0
  while IFS="$(printf '\t')" read -r tid kind; do
    [ -n "$tid" ] || continue
    case "$kind" in
      scheduled) occ_terminal=$((occ_terminal+1)) ;;
      manual) ;;
      nonterminal) { _wc_refuse "nonterminal_peer:$tid"; return 2; } ;;
      *) { _wc_refuse "peer_record_incomplete:$tid"; return 2; } ;;
    esac
  done < "$ids"
  if [ "$occ_terminal" -lt 2 ]; then
    { _wc_refuse "report_only_ordinal:$occ_terminal" "report_only"; return 2; }
  fi
  join_digest="$(python3 -c 'import hashlib,sys; print(hashlib.sha256(open(sys.argv[1],"rb").read()).hexdigest())' "$ids")" || return 2
  if [ -n "${WC_JOIN_DIGEST:-}" ] && [ "$WC_JOIN_DIGEST" != "$join_digest" ]; then
    { _wc_refuse "peer_history_changed"; return 2; }
  fi
  WC_JOIN_DIGEST="$join_digest"; export WC_JOIN_DIGEST
  return 0
}

run_cleanup_candidate() {
  CANDIDATE="${1:?candidate}"; CONTAINING="${2:-$1}"
  export CANDIDATE CONTAINING
  export GIT_OPTIONAL_LOCKS=0
  if [ -z "${WC_ATTEMPT:-}" ]; then
    # Direct Bash use is the same one-journal driver, including terminal acknowledgement.
    if [ -z "${WC_MANIFEST:-}" ] || [ -z "${WC_HISTORY:-}" ] || \
        [ -z "${WC_JOURNAL:-}" ] || [ -z "${WC_EVIDENCE_DIR:-}" ]; then
      _wc_evidence_failure "bound_evidence_sink_required"; return 3
    fi
    python3 "$_WC_RUNNER_SKILL_DIR/scripts/run_cleanup_batch.py" \
      --manifest "$WC_MANIFEST" --history-exclusions "$WC_HISTORY" --journal "$WC_JOURNAL" \
      --evidence-dir "$WC_EVIDENCE_DIR" --max-candidates 40 --only-candidate "$CANDIDATE" --only-containing "$CONTAINING"
    return $?
  fi
  python3 "$_WC_RUNNER_SKILL_DIR/scripts/prepare_cleanup.py" attempt-check \
    --attempt "$WC_ATTEMPT" || { _wc_evidence_failure "attempt_binding_invalid"; return 3; }
  if ! WC_TMP="$(mktemp -d "$WC_ATTEMPT/gates.XXXXXX")"; then
    { _wc_refuse "scratch"; return 2; }
  fi
  case "${CLEANUP_MARKER:-}" in
    "HAPPYRANCH SYSTEM WORKSPACE CLEANUP RUN (manual-dispatch)"|\
    "HAPPYRANCH SYSTEM WORKSPACE CLEANUP RUN (daemon-triggered)") ;;
    *) { _wc_refuse "marker_not_exact" "inventory_only"; return 2; } ;;
  esac
  if [ -z "$WORKSPACE" ] || [ -z "$PRIMARY" ] || [ -z "$AGENT" ] || \
       [ -z "$ORG" ] || [ -z "${ACTING_TASK:-}" ] || [ -z "${SESSION_ID:-}" ]; then
    { _wc_refuse "scope_unset" "inventory_only"; return 2; }
  fi
  WC_JOIN_DIGEST=""; export WC_JOIN_DIGEST

  TASK="$(basename "$CONTAINING")"
  case "$TASK" in
    TASK-*) ;;
    *) { _wc_refuse "task_mapping"; return 2; } ;;
  esac
  local branch gate_rc
  if ! branch="$(git -C "$CONTAINING" rev-parse --abbrev-ref HEAD 2>/dev/null)"; then
    { _wc_refuse "containing_unreadable"; return 2; }
  fi
  if [ "$branch" != "task/$TASK" ]; then
    { _wc_refuse "task_mapping_branch"; return 2; }
  fi

  TASK_JSON="$WC_TMP/task.json"; export TASK_JSON
  if ! _wc_census_read "$WC_TMP/task.native.json" "$TASK_JSON" happyranch recall --org "$ORG" "$TASK" 2>/dev/null; then
    { _wc_refuse "authoritative_task_unavailable"; return 2; }
  fi
  local owner task_status bytes_before cache_status_before cache_source_before
  owner="$(python3 -c 'import json,sys; print(json.load(open(sys.argv[1])).get("assigned_agent") or "")' "$TASK_JSON")"
  task_status="$(python3 -c 'import json,sys; print(json.load(open(sys.argv[1])).get("status") or "")' "$TASK_JSON")"
  if [ "$owner" != "$AGENT" ]; then
    { _wc_refuse "owner_mismatch"; return 2; }
  fi
  case "$task_status" in
    completed|failed|cancelled|superseded) ;;
    *) { _wc_refuse "target_nonterminal"; return 2; } ;;
  esac
  if _wc_is_cache; then AGE_SECONDS=86400; else AGE_SECONDS=604800; fi
  export AGE_SECONDS

  WC_GATE_REASON=""; export WC_GATE_REASON
  if _wc_run_gates gate; then
    :
  else
    gate_rc=$?
    if [ "$gate_rc" -eq 2 ]; then return 2; fi
    { _wc_refuse "${WC_GATE_REASON:-eligibility_gate}"; return 2; }
  fi
  if ! _wc_join; then return 2; fi
  # Preserve admission evidence; capture and compare a separate current target
  # recall before the complete pre-action pass. Never reuse task.json as current.
  local fresh_task_json="$WC_TMP/pre-action-task.json" target_check_rc=0
  if ! _wc_census_read "$WC_TMP/pre-action-task.native.json" "$fresh_task_json" happyranch recall --org "$ORG" "$TASK" 2>/dev/null; then
    { _wc_refuse "pre_action_task_unavailable"; return 2; }
  fi
  python3 - "$_WC_RUNNER_SKILL_DIR/scripts" "$TASK_JSON" "$fresh_task_json" "$TASK" "$AGENT" <<'PY_TARGET' || target_check_rc=$?
import json, sys
sys.dont_write_bytecode = True
sys.path.insert(0, sys.argv[1])
from prepare_cleanup import aware_instant

def unique(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("duplicate_task_key")
        result[key] = value
    return result

def projection(path):
    with open(path, encoding="utf-8") as handle:
        record = json.load(handle, object_pairs_hook=unique)
    if not isinstance(record, dict):
        raise ValueError("task_not_object")
    for key in ("task_id", "assigned_agent", "status", "completed_at"):
        if not isinstance(record.get(key), str) or not record[key]:
            raise ValueError("task_field_invalid")
    aware_instant(record["completed_at"])
    if "output_summary" not in record:
        raise ValueError("task_protection_missing")
    for key in ("output_summary", "note"):
        if record.get(key) is not None and not isinstance(record[key], str):
            raise ValueError("task_protection_invalid")
    for key in ("risks", "risks_flagged"):
        value = record.get(key)
        if value is not None and (not isinstance(value, list) or any(not isinstance(item, str) for item in value)):
            raise ValueError("task_risks_invalid")
    # Keep literal timestamps and every protection field, including deferrals.
    return {key: record.get(key) for key in (
        "task_id", "assigned_agent", "status", "completed_at", "output_summary",
        "note", "risks", "risks_flagged",
    )}

try:
    admitted, fresh = map(projection, sys.argv[2:4])
    if admitted["task_id"] != sys.argv[4] or admitted["assigned_agent"] != sys.argv[5]:
        raise ValueError("admitted_target_mismatch")
except (OSError, ValueError, TypeError, KeyError):
    raise SystemExit(1)
raise SystemExit(0 if admitted == fresh else 2)
PY_TARGET
  case "$target_check_rc" in
    0) ;;
    2) { _wc_refuse "pre_action_task_changed"; return 2; } ;;
    *) { _wc_refuse "pre_action_task_invalid"; return 2; } ;;
  esac
  TASK_JSON="$fresh_task_json"; export TASK_JSON
  # The same-context fresh scan and every other gate immediately precede the
  # literal action. Unknown/refusal never falls through to mutation.
  WC_GATE_REASON=""; export WC_GATE_REASON
  if _wc_run_gates pre_action_gate; then
    :
  else
    { _wc_refuse "${WC_GATE_REASON:-pre_action_eligibility_gate}"; return 2; }
  fi

  if ! bytes_before="$(_wc_measure_path "$CANDIDATE")"; then
    { _wc_refuse "pre_action_measurement_failed"; return 2; }
  fi

  case "$(basename "$CANDIDATE")" in
    node_modules|.venv)
      cache_status_before="$WC_TMP/cache-status-before"
      if ! git -C "$CONTAINING" status --porcelain=v1 -z > "$cache_status_before"; then
        { _wc_refuse "cache_status_unavailable"; return 2; }
      fi
      if ! cache_source_before="$(_wc_source_digest "$CONTAINING")"; then
        { _wc_refuse "cache_source_digest_unavailable"; return 2; }
      fi
      python3 "$_WC_RUNNER_SKILL_DIR/scripts/prepare_cleanup.py" cache-index \
        --containing "$CONTAINING" > "$WC_TMP/cache-index-before.json" || { _wc_refuse "cache_index_unavailable"; return 2; }
      if ! _wc_snapshot_tree; then
        { _wc_refuse "action_boundary_changed"; return 2; }
      fi
      if ! _wc_publish_eligible "$bytes_before"; then
        _wc_evidence_failure "eligibility_publication_or_revalidation_failed"; return 3
      fi
      _wc_owner_idle isolate || { _wc_refuse "$WC_GATE_REASON"; return 2; }
      if ! _wc_isolate_cache; then
        if [ "${WC_CACHE_ISOLATED:-}" = "1" ]; then
          _wc_restore_isolated_cache || { _wc_anomaly_receipt "isolation_restore_failed" "$bytes_before" "isolation_anomaly"; return 3; }
        fi
        # Directory creation is mutation. An unset rename marker proves nothing.
        if [ "${WC_ISOLATION_CREATED:-}" = "1" ]; then
          if _wc_restoration_proven; then
            { _wc_refuse "action_isolation_changed"; return 2; }
          fi
          _wc_anomaly_receipt "isolation_residue_or_restoration_unproven" "$bytes_before" "isolation_anomaly"
          return 3
        fi
        _wc_evidence_failure "isolation_creation_unproven"; return 3
      fi
      local delete_rc=0
      _wc_delete_isolated_cache || delete_rc=$?
      if [ "$delete_rc" -ne 0 ]; then
        if [ ! -e "${WC_DELETE_STARTED:-}" ]; then
          if ! _wc_restore_isolated_cache || ! _wc_restoration_proven; then
            _wc_anomaly_receipt "isolation_restore_failed" "$bytes_before" "isolation_anomaly"
            return 3
          fi
          case "$delete_rc" in
            20|21|22) _wc_owner_reason "$delete_rc"; _wc_refuse "$WC_GATE_REASON"; return 2 ;;
            23) _wc_evidence_failure "native_capture_or_publication_uncertain"; return 3 ;;
          esac
        fi
        _wc_action_failure "action_failed" "$bytes_before"; return $?
      fi
      if [ -e "$WC_ISOLATED_CANDIDATE" ] || [ -L "$WC_ISOLATED_CANDIDATE" ]; then
        _wc_restore_isolated_cache >/dev/null 2>&1 || :
        _wc_action_failure "action_residual" "$bytes_before"; return $?
      fi
      if [ -e "$WC_ISOLATION_DIR" ] || [ -L "$WC_ISOLATION_DIR" ]; then
        _wc_action_failure "action_isolation_residual" "$bytes_before"; return $?
      fi
      local cache_status_after
      cache_status_after="$WC_TMP/cache-status-after"
      if ! git -C "$CONTAINING" status --porcelain=v1 -z > "$cache_status_after"; then
        _wc_action_failure "post_action_git_status_unavailable" "$bytes_before"; return $?
      fi
      if ! cmp -s "$cache_status_after" "$cache_status_before"; then
        _wc_action_failure "post_action_source_or_status_changed" "$bytes_before"; return $?
      fi
      if [ "$cache_source_before" != "$(_wc_source_digest "$CONTAINING")" ]; then
        _wc_action_failure "post_action_source_or_status_changed" "$bytes_before"; return $?
      fi
      python3 "$_WC_RUNNER_SKILL_DIR/scripts/prepare_cleanup.py" cache-index \
        --containing "$CONTAINING" > "$WC_TMP/cache-index-after.json" || { _wc_action_failure "post_action_index_unavailable" "$bytes_before"; return $?; }
      if ! cmp -s "$WC_TMP/cache-index-before.json" "$WC_TMP/cache-index-after.json"; then
        _wc_action_failure "post_action_index_changed" "$bytes_before"; return $?
      fi
      if ! _wc_verify_post_action; then
        _wc_action_failure "post_action_candidate_or_protected_changed" "$bytes_before"; return $?
      fi
      if ! _wc_removed_receipt "removed_cache" "$bytes_before"; then
        _wc_action_failure "receipt_generation_failed" "$bytes_before"; return $?
      fi ;;
    *)
      if ! _wc_snapshot_tree; then
        { _wc_refuse "action_boundary_changed"; return 2; }
      fi
      if ! _wc_publish_eligible "$bytes_before"; then
        _wc_evidence_failure "eligibility_publication_or_revalidation_failed"; return 3
      fi
      _wc_owner_idle remove || { _wc_refuse "$WC_GATE_REASON"; return 2; }
      WC_DELETE_STARTED="$WC_TMP/worktree-remove-invoked"; export WC_DELETE_STARTED
      if ! printf 'git-worktree-remove-invoked\n' > "$WC_DELETE_STARTED"; then
        { _wc_refuse "action_marker_failed"; return 2; }
      fi
      if ! git -C "$PRIMARY" worktree remove "$CANDIDATE"; then
        _wc_action_failure "action_failed" "$bytes_before"; return $?
      fi
      if ! _wc_verify_post_action; then
        _wc_action_failure "post_action_candidate_or_protected_changed" "$bytes_before"; return $?
      fi
      if ! _wc_removed_receipt "removed_worktree" "$bytes_before"; then
        _wc_action_failure "receipt_generation_failed" "$bytes_before"; return $?
      fi ;;
  esac
  return 0
}

if [ "${BASH_SOURCE[0]}" = "$0" ]; then
  if [ "$#" -lt 1 ] || [ "$#" -gt 2 ]; then
    printf 'usage: %s <candidate> [containing-worktree]\n' "$0" >&2
    exit 2
  fi
  run_cleanup_candidate "$1" "${2:-$1}"
  runner_rc=$?
  if [ "${WC_NATIVE_UNCERTAIN:-}" = 1 ] || [ -f "${WC_ATTEMPT:-}/evidence-failed" ]; then runner_rc=3; fi
  exit "$runner_rc"
fi
