#!/usr/bin/env bash
# Task-private venue for Settings → Secrets browser evidence (org secrets v1,
# Slice C). Not a required check. Synthetic data only: a private D-Bus session
# and gnome-keyring under the caller's task temp dir, a disposable daemon
# started from THIS worktree's source, and a synthetic runtime/orgs. It never
# touches the user's session bus, login keyring or real HappyRanch home.
#
#   bash web/scripts/org-secrets-venue.sh <task-tmp> <venv> <dist> <out> [phases]
#
# <task-tmp>: private scratch (data); sockets use a short mktemp dir under /tmp
# (the gnome-keyring control socket path must stay under ~107 bytes).
# phases default: "AV FX LK RC RL". Each phase writes <out>/<phase>/receipt.json.
set -uo pipefail

if [ "${1:-}" != "--inner" ]; then
  T=$(cd "$1" && pwd -P); VENV=$2; DIST=$3; OUT=$4; PHASES=${5:-"AV FX LK RC RL"}
  WT=$(cd "$(dirname "$0")/../.." && pwd -P)
  S=$(mktemp -d /tmp/hros-s-XXXX); chmod 700 "$S"
  mkdir -p "$T/vhome" "$OUT"
  env -i PATH="$(dirname "$(command -v node)"):/usr/bin:/bin" HOME="$T/vhome" XDG_RUNTIME_DIR="$S" \
    XDG_DATA_HOME="$T/vhome/.local/share" XDG_CONFIG_HOME="$T/vhome/.config" XDG_CACHE_HOME="$T/vhome/.cache" \
    LANG=C.UTF-8 TMPDIR="$T" HROS_TAG=hros-venue HROS_CASES="${HROS_CASES:-}" \
    dbus-run-session -- bash "$0" --inner "$T" "$VENV" "$DIST" "$OUT" "$PHASES" "$WT"
  rc=$?
  rm -rf "$S"
  # Leftover scan (environ tag) — must be empty.
  left=0
  for pid in $(pgrep -u "$(id -u)" -f 'gnome-keyring-daemon|dbus-daemon|runtime.daemon' || true); do
    if tr '\0' '\n' < "/proc/$pid/environ" 2>/dev/null | grep -qx 'HROS_TAG=hros-venue'; then left=$((left + 1)); kill "$pid" 2>/dev/null; fi
  done
  echo "venue exit=$rc leftovers=$left"
  exit "$rc"
fi

shift
T=$1; VENV=$2; DIST=$3; OUT=$4; PHASES=$5; WT=$6
PW='synthetic-keyring-pass-hros'
DH="$T/dh"
PY="$VENV/bin/python"
log() { echo "[venue] $*"; }

keyring_up() {
  printf '%s' "$PW" | gnome-keyring-daemon --daemonize --unlock >/dev/null 2>&1
  gnome-keyring-daemon --start --components=secrets >/dev/null 2>&1
  for _ in $(seq 1 50); do
    if dbus-send --session --print-reply --dest=org.freedesktop.DBus /org/freedesktop/DBus org.freedesktop.DBus.NameHasOwner string:org.freedesktop.secrets 2>/dev/null | grep -q 'boolean true'; then return 0; fi
    sleep 0.2
  done
  return 1
}
keyring_down() {
  for pid in $(pgrep -u "$(id -u)" -x gnome-keyring-d || true); do
    if tr '\0' '\n' < "/proc/$pid/environ" 2>/dev/null | grep -qx 'HROS_TAG=hros-venue'; then kill "$pid"; fi
  done
  sleep 0.5
}
collection() { "$PY" -I -c "import secretstorage as s; c=s.Collection(s.dbus_init()); $1"; }

DPID=
daemon_up() {
  if [ -f "$DH/daemon.pid" ] && kill -0 "$(cat "$DH/daemon.pid")" 2>/dev/null; then log "refusing: daemon already alive on this home"; return 1; fi
  rm -f "$DH/daemon.port"
  mkdir -p "$DH"
  (cd "$WT" && HAPPYRANCH_DAEMON_HOME="$DH" HAPPYRANCH_DAEMON_PORT=0 exec "$PY" -m runtime.daemon >>"$T/daemon.out" 2>&1) &
  DPID=$!
  for _ in $(seq 1 300); do
    if [ -s "$DH/daemon.port" ] && [ -s "$DH/daemon.token" ] && "$PY" -I -c "import socket,sys; socket.create_connection(('127.0.0.1', int(open(sys.argv[1]).read())), 1).close()" "$DH/daemon.port" 2>/dev/null; then return 0; fi
    sleep 0.2
  done
  return 1
}
daemon_down() {
  [ -n "$DPID" ] && kill -TERM "$DPID" 2>/dev/null
  for _ in $(seq 1 50); do kill -0 "$DPID" 2>/dev/null || break; sleep 0.2; done
  DPID=
}
runner() { node "$WT/web/scripts/org-secrets-browser-cases.mjs" --dist "$DIST" --daemon-home "$DH" --out "$OUT/$1" --head "$(git -C "$WT" rev-parse HEAD)" --phase "$1" --daemon-out "$T/daemon.out" --runtime-root "$T/vhome/rt" --sentinel-carry "$T/sentinels.json" ${HROS_CASES:+--cases "$HROS_CASES"}; }
trap 'daemon_down; keyring_down' EXIT

log "step1 keyring"; keyring_up || { log "NO AVAILABLE STORE (keyring)"; exit 3; }
log "step1 locked=$(collection 'print(c.is_locked())')"
log "step2 daemon"; daemon_up || { log "NO AVAILABLE STORE (daemon)"; exit 3; }
"$PY" -I - "$DH" "$T/vhome/rt" <<'EOF' || { echo "[venue] bootstrap failed"; exit 3; }
import json, sys, urllib.request
home, rt = sys.argv[1], sys.argv[2]
port = open(f'{home}/daemon.port').read().strip(); token = open(f'{home}/daemon.token').read().strip()
def call(method, path, body=None):
    req = urllib.request.Request(f'http://127.0.0.1:{port}/api/v1{path}', method=method, data=None if body is None else json.dumps(body).encode(),
        headers={'Authorization': f'Bearer {token}', 'Content-Type': 'application/json'})
    try:
        with urllib.request.urlopen(req) as r: return r.status, json.loads(r.read() or b'null')
    except urllib.error.HTTPError as e: return e.code, None
print('[venue] runtime', call('POST', '/runtime', {'path': rt})[0])
for slug in ('demo', 'demo2'): print('[venue] org', slug, call('POST', '/orgs', {'slug': slug})[0])
st, meta = call('GET', '/orgs/demo/secrets'); print('[venue] step3 GET /secrets', st, meta and meta['key_state'])
EOF
RC=0
for P in $PHASES; do
  case "$P" in
    AV|FX) log "phase $P"; runner "$P" || RC=1 ;;
    LK)
      log "phase LK: stop daemon, lock collection, restart on the same home"
      daemon_down; collection 'c.lock(); print("[venue] locked", c.is_locked())'
      daemon_up || { log "daemon restart failed"; RC=1; continue; }
      runner LK || RC=1 ;;
    RC)
      log "phase RC: runner waits; controller unlocks via a fresh task-owned keyring"
      rm -f "$OUT/RC/await-unlock" "$OUT/RC/unlocked"; mkdir -p "$OUT/RC"
      runner RC & RPID=$!
      for _ in $(seq 1 300); do [ -f "$OUT/RC/await-unlock" ] && break; sleep 0.2; done
      keyring_down; keyring_up && log "unlocked=$(collection 'print(not c.is_locked())')" && touch "$OUT/RC/unlocked"
      wait "$RPID" || RC=1 ;;
    RL)
      log "phase RL: lock collection while the daemon holds the key"
      collection 'c.lock(); print("[venue] relocked", c.is_locked())'
      runner RL || RC=1 ;;
  esac
done
exit "$RC"
