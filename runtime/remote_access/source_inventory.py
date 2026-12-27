"""Advisory and under-flock Home inventory. Only fixed, read-only native queries."""
from __future__ import annotations

import fcntl
import hashlib
import json
import os
import re
import selectors
import shlex
import stat
import subprocess
import time
from ipaddress import ip_address
from pathlib import Path
from typing import Iterator

if __package__:
    from . import source_record as record
elif __name__ == 'happyranch_fixed_source_inventory':
    import happyranch_fixed_source_record as record
else:
    import source_record as record

_ROOT = Path('/')
_OWNER = (0, 0)
PREFIX = 'opt/happyranch-desktop'
MANIFEST = 'source-home-manifest.json'
WORKER = PREFIX + '/python/lib/python3.12/site-packages/runtime/remote_access/'
SIBLINGS = PREFIX + '/libexec/remote-access/'
UNIT_PATH = 'usr/lib/systemd/system/'
HELPER = 'happyranch-remote-access-helper.service'
RENEW = 'happyranch-remote-access-policy-renew'
WATCHER = 'happyranch-source-watcher.service'
INERT = (HELPER, RENEW + '.service', RENEW + '.timer')
MANAGED = ('happyranch-managed.target', 'happyranch-connector.service',
           'happyranch-tsnet-sidecar.service', 'happyranch-release-verifier.socket',
           'happyranch-release-verifier.service', 'happyranch-headscale.service')
BUS = 'ai.happyranch.RemoteAccess1'
REGISTRATION = ('usr/share/dbus-1/system.d/' + BUS + '.conf',
                'usr/share/dbus-1/system-services/' + BUS + '.service',
                'usr/share/polkit-1/actions/ai.happyranch.remote-access.policy',
                'usr/lib/tmpfiles.d/happyranch-ufw-lock.conf',
                'usr/lib/systemd/user/happyranch-daemon.service')
FIXED = (*REGISTRATION, *(UNIT_PATH + name for name in INERT),
         'usr/share/doc/happyranch/build-info.json', PREFIX + '/build-info.json',
         PREFIX + '/bin/happyranch-remote-access-helper', PREFIX + '/bin/happyranch-remote-access-policy-renew',
         PREFIX + '/bin/happyranch-tsnet-sidecar', PREFIX + '/python/bin/python3.12',
         PREFIX + '/libexec/headscale/headscale', SIBLINGS + 'happyranch-home-ca',
         SIBLINGS + 'happyranch-home-admin',
         *(SIBLINGS + module + '.py' for module in (
             'remote_access_helper', 'helper_owner', 'helper_control', 'release_verifier',
             'status_v2', 'home_audit', 'helper_generation', 'helper_lifecycle', 'helper_invite')),
         WORKER + 'home_activation_backend.py', WORKER + 'installer.py', WORKER + 'route_policy.json')
LAUNCHER = PREFIX + '/bin/happyranch-source-home-v1'
COMPANION = (LAUNCHER, UNIT_PATH + WATCHER, SIBLINGS + 'source_service.py', SIBLINGS + 'source_watcher.py',
             *(PREFIX + '/bin/' + mod + '.py' for mod in ('source_files', 'source_health', 'source_proof')))
EXECUTABLES = (LAUNCHER, PREFIX + '/bin/source-home-inspect', PREFIX + '/bin/happyranch-remote-access-helper',
               PREFIX + '/bin/happyranch-remote-access-policy-renew', PREFIX + '/bin/happyranch-tsnet-sidecar',
               PREFIX + '/python/bin/python3.12', PREFIX + '/libexec/headscale/headscale',
               SIBLINGS + 'happyranch-home-ca', SIBLINGS + 'happyranch-home-admin')
NEW = (*COMPANION, PREFIX + '/bin/source-home-inspect', SIBLINGS + 'source_inventory.py',
       SIBLINGS + 'source_record.py', WORKER + 'source_ownership.py',
       WORKER + 'source_inventory.py', WORKER + 'source_record.py')


class _Stop(Exception):
    pass


def _require(condition, state='unverified'):
    if not condition:
        raise _Stop(state)


def _query(*command):
    limit = 4 << 20
    data = bytearray()
    env = {'LC_ALL': 'C', 'PATH': '/usr/sbin:/usr/bin:/sbin:/bin'}
    with subprocess.Popen(command, cwd='/', env=env, stdin=subprocess.DEVNULL,
                          stdout=subprocess.PIPE, stderr=subprocess.DEVNULL) as child:
        deadline = time.monotonic() + 4
        try:
            with selectors.DefaultSelector() as selector:
                selector.register(child.stdout, selectors.EVENT_READ)
                while True:
                    remaining = deadline - time.monotonic()
                    if remaining <= 0 or not selector.select(remaining):
                        raise subprocess.TimeoutExpired(command, 4)
                    chunk = os.read(child.stdout.fileno(), min(65536, limit + 1 - len(data)))
                    if not chunk:
                        break
                    data.extend(chunk)
                    _require(len(data) <= limit)
            code = child.wait(timeout=max(0, deadline - time.monotonic()))
        finally:
            if child.poll() is None:
                child.kill()
                child.wait()
    if code:
        raise subprocess.CalledProcessError(code, command, output=bytes(data))
    return data.decode()


def _same(before: os.stat_result, after: os.stat_result) -> None:
    _require(before[:7] == after[:7] and before.st_ctime_ns == after.st_ctime_ns
             and before.st_mtime_ns == after.st_mtime_ns)


def _open_fixed(path: Path, *, mode: int | None = None, limit: int = 4 << 20) -> int:
    # Reject aliases before any data-capable open. Pin the inspected inode
    # with O_PATH so even a last-moment name substitution cannot redirect it.
    parents = list(path.parents)
    if _ROOT in parents:
        parents = parents[:parents.index(_ROOT)]
    for parent in reversed(parents):
        info = parent.lstat()
        _require(stat.S_ISDIR(info.st_mode) and info.st_uid == _OWNER[0] and not info.st_mode & 0o022)
    info = path.lstat()
    _require(stat.S_ISREG(info.st_mode) and info.st_nlink == 1 and (info.st_uid, info.st_gid) == _OWNER
             and not info.st_mode & 0o7022 and info.st_size <= limit
             and (mode is None or stat.S_IMODE(info.st_mode) == mode))
    pin = os.open(path, os.O_PATH | os.O_NOFOLLOW | os.O_CLOEXEC)
    try:
        _same(info, os.fstat(pin))
        fd = os.open(f'/proc/self/fd/{pin}', os.O_RDONLY | os.O_CLOEXEC | os.O_NONBLOCK)
        try:
            _same(info, os.fstat(fd))
            _same(info, path.lstat())
            return fd
        except BaseException:
            os.close(fd)
            raise
    finally:
        os.close(pin)


def _file(path, *, digest=None, mode=None, limit=None):
    limit = limit or (256 << 20 if digest else 4 << 20)
    fd = _open_fixed(path, mode=mode, limit=limit)
    try:
        info = os.fstat(fd)
        _require(info.st_size <= limit and info.st_nlink == 1)
        result = hashlib.new(digest) if digest else bytearray()
        remaining = info.st_size
        while remaining:
            chunk = os.read(fd, min(remaining, 1 << 20))
            _require(chunk)
            remaining -= len(chunk)
            if digest:
                result.update(chunk)
            else:
                result.extend(chunk)
        _same(info, os.fstat(fd))
        _same(info, path.lstat())
        return result.hexdigest() if digest else bytes(result)
    finally:
        os.close(fd)


def _directory(relative, owner=None, mode=None):
    path = _ROOT
    for part in Path(relative).parts:
        path /= part
        try:
            info = path.lstat()
        except FileNotFoundError:
            return None
        expected = owner if path == _ROOT / relative and owner else _OWNER
        _require(stat.S_ISDIR(info.st_mode) and (info.st_uid, info.st_gid) == expected
                 and not info.st_mode & 0o022, 'foreign-path')
    if mode is not None:
        modes = mode if isinstance(mode, tuple) else (mode,)
        _require(stat.S_IMODE(info.st_mode) in modes, 'foreign-path')
    return path


def _names(path):
    if path is None:
        return set()
    with os.scandir(path) as entries:
        result = set()
        for index, entry in enumerate(entries):
            _require(index < 8192)
            result.add(entry.name)
        return result


def _python_link(prefix: Path) -> None:
    link = prefix / 'python/bin/python3'
    info = link.lstat()
    _require(stat.S_ISLNK(info.st_mode) and (info.st_uid, info.st_gid) == _OWNER and info.st_nlink == 1
             and os.readlink(link) == 'python3.12', 'mixed-package')


def _package(prefix):
    expected = _file(prefix / MANIFEST)
    spec = json.loads(expected)
    members = spec['members']
    _require(set((*FIXED, *NEW)) <= members.keys() and len(members) <= 512, 'mixed-package')
    # The trusted staging manifest only permits the fixed set and Python siblings.
    for name in members:
        _require(name in FIXED + NEW or any(name.startswith(base) and
                 re.fullmatch('[A-Za-z0-9_]+[.]py', name[len(base):]) for base in (WORKER, SIBLINGS)),
                 'mixed-package')
    for name, (mode, digest) in members.items():
        _require(name not in EXECUTABLES or mode == 0o755, 'mixed-package')
        _require(_file(prefix.parent.parent / name, digest='sha256', mode=mode) == digest,
                 'mixed-package')
    staged = _file(prefix / 'build-info.json')
    _require(re.fullmatch('[a-f0-9]{40}', json.loads(staged)['source_sha'])
             and _file(prefix.parent.parent / 'usr/share/doc/happyranch/build-info.json') == staged,
             'mixed-package')
    _python_link(prefix)
    rows = _query('/usr/bin/dpkg-query', '-W', '-f=${Package} ${db:Status-Status} ${Version}\\n').splitlines()
    _require(rows and all(len(line.split()) in (2, 3) for line in rows))
    installed = [line.split()[1:] for line in rows if line.split()[0] == 'happyranch']
    if not installed:
        _require(_directory(PREFIX) is None, 'partial-package')
        for name in FIXED + NEW:
            parent = _directory(str(Path(name).parent))
            _require(Path(name).name not in _names(parent), 'partial-package')
        return 'absent'
    _require(len(installed) == 1 and installed[0][0] == 'installed', 'partial-package')
    # The service UID is neither root nor in the root group (_accounts).
    # Check the installed paths even when the trusted stage is separate or
    # the account has not been created yet. Never require a public stage.
    for relative in (PREFIX + '/bin', PREFIX + '/python/bin', WORKER, SIBLINGS):
        path = _ROOT
        for part in Path(relative).parts:
            path /= part
            info = path.lstat()
            _require(stat.S_ISDIR(info.st_mode) and (info.st_uid, info.st_gid) == _OWNER
                     and not info.st_mode & 0o022 and info.st_mode & stat.S_IXOTH, 'mixed-package')
    _python_link(_ROOT / PREFIX)
    version = installed[0][1]
    if version != spec['version']:
        # No execution of installed code. Only a strictly older, intact Debian
        # payload can be a candidate for separate replacement.
        _require(re.fullmatch(r'[0-9][a-zA-Z0-9.+:~-]*', version))
        _query('/usr/bin/dpkg', '--compare-versions', version, 'lt', spec['version'])
        sums = _file(_ROOT / 'var/lib/dpkg/info/happyranch.md5sums').decode().splitlines()
        _require(len(sums) <= 65536, 'mixed-package')
        old = {}
        for line in sums:
            _require(len(line) <= 4096 and re.fullmatch('[0-9a-f]{32}  [^\\x00]+', line)
                     and line[34:] not in old, 'mixed-package')
            old[line[34:]] = line[:32]
        _require(set(FIXED) <= old.keys(), 'mixed-package')
        # No checksum entry may select an arbitrary file to read. Validate
        # the entire old Home namespace, including entries absent on disk.
        additions = set(NEW).difference(COMPANION) | {PREFIX + '/' + MANIFEST}
        if set(COMPANION).intersection(old):
            additions.update(COMPANION)
        _require(not additions.intersection(old) or additions <= old.keys(), 'mixed-package')
        relevant = {name for name in old if name.startswith((SIBLINGS, WORKER))}
        _require(len(relevant) <= 512, 'mixed-package')
        for base in (SIBLINGS, WORKER):
            actual = {base + leaf for leaf in _names(_directory(base))}
            _require(actual == {name for name in relevant if name.startswith(base)}, 'mixed-package')
            for name in actual:
                _require(name in FIXED + NEW or re.fullmatch('[A-Za-z0-9_]+[.]py', name[len(base):]),
                         'mixed-package')
        for name in relevant.union(FIXED, NEW, (PREFIX + '/' + MANIFEST,)):
            if name in old:
                mode = 0o755 if name in EXECUTABLES else None
                _require(_file(_ROOT / name, digest='md5', mode=mode) == old[name], 'mixed-package')
            else:
                _require(Path(name).name not in _names(_directory(str(Path(name).parent))), 'mixed-package')
        return 'older'
    _require(_file(_ROOT / PREFIX / MANIFEST) == expected, 'mixed-package')
    if prefix != _ROOT / PREFIX:
        for name, (mode, digest) in members.items():
            _require(_file(_ROOT / name, digest='sha256', mode=mode) == digest, 'mixed-package')
    for base in (WORKER, SIBLINGS):
        _require({base + leaf for leaf in _names(_directory(base))} ==
                 {name for name in members if name.startswith(base)}, 'mixed-package')
    return 'matching'


def _units(package):
    allowed = {UNIT_PATH + name for name in (*INERT, WATCHER)} if package != 'absent' else set()
    paths = ['etc/systemd/system.control', 'run/systemd/system.control', 'run/systemd/transient',
             'run/systemd/generator.early', 'etc/systemd/system', 'etc/systemd/system.attached',
             'run/systemd/system', 'run/systemd/system.attached', 'run/systemd/generator',
             'usr/local/lib/systemd/system', 'usr/lib/systemd/system', 'run/systemd/generator.late']
    try:
        alias = (_ROOT / 'lib').lstat()
    except FileNotFoundError:
        pass
    else:
        if stat.S_ISLNK(alias.st_mode):
            _require(os.readlink(_ROOT / 'lib') in ('usr/lib', '/usr/lib'))
        else:
            paths.append('lib/systemd/system')
    # Same search roots, file/depth limits and activation references as
    # ManagedInstaller._headscale_cleanup_links. Never follow an alias.
    remaining = 65536

    def scan(relative: str, depth: int = 0, dbus: bool = False) -> None:
        nonlocal remaining
        _require(depth <= 32)
        path = _directory(relative)
        for name in _names(path):
            remaining -= 1
            _require(remaining >= 0)
            key = relative + '/' + name
            if key in allowed or (dbus and package != 'absent' and key in REGISTRATION):
                continue
            state = 'mixed-package' if dbus else 'unit-residue'
            if not dbus and depth == 0:
                _require(name != 'service.d', state)
            _require(name not in MANAGED and 'happyranch' not in name.lower(), state)
            entry = path / name
            info = entry.lstat()
            if relative.endswith(('.wants', '.requires', '.upholds')):
                _require(stat.S_ISLNK(info.st_mode), state)
            if stat.S_ISLNK(info.st_mode):
                _require('happyranch' not in os.readlink(entry).lower(), state)
            elif stat.S_ISDIR(info.st_mode):
                scan(key, depth + 1, dbus)
            elif (dbus or name.endswith(('.service', '.socket', '.target', '.device', '.mount',
                                         '.automount', '.swap', '.timer', '.path', '.slice', '.scope'))
                  or (relative.endswith('.d') and name.endswith('.conf'))):
                _require(b'happyranch' not in _file(entry, limit=65536).lower(), state)

    for relative in paths:
        scan(relative)
    for path in ('etc/dbus-1/system-services', 'usr/local/share/dbus-1/system-services',
                 'etc/dbus-1/system.d', 'usr/share/dbus-1/system-services', 'usr/share/dbus-1/system.d'):
        scan(path, dbus=True)


def _services(package, resident=None):
    # Query the bus daemon itself. Never call the activatable Home name.
    bus = ('/usr/bin/busctl', '--system', '--auto-start=no', 'call',
           'org.freedesktop.DBus', '/org/freedesktop/DBus', 'org.freedesktop.DBus')
    running = {}
    if resident is None:
        _require(_query(*bus, 'NameHasOwner', 's', BUS).strip() == 'b false', 'resident-helper')
    else:
        owner, watcher = resident
        _require(package == 'matching' and re.fullmatch(r':[0-9]+[.][0-9]+', owner)
                 and _query(*bus, 'GetNameOwner', 's', BUS).strip() == f's "{owner}"'
                 and _query(*bus, 'GetConnectionUnixProcessID', 's', owner).strip() == f'u {os.getpid()}'
                 and _query(*bus, 'GetConnectionUnixUser', 's', owner).strip() == 'u 0', 'resident-helper')
        running[HELPER] = os.getpid()
        if watcher is not None:
            running[WATCHER] = watcher
    units = (*INERT, WATCHER) if package == 'matching' else INERT
    for command in ('list-jobs', 'list-units'):
        lines = _query('/usr/bin/systemctl', '--system', '--no-pager', '--plain', '--no-legend',
                       '--all', command).splitlines()
        for line in lines:
            if 'happyranch' in line.lower():
                fields = line.split()
                _require(package != 'absent' and command != 'list-jobs' and len(fields) >= 4
                         and fields[0] in units and fields[1] == 'loaded'
                         and (fields[2:4] == ['active', 'running'] if fields[0] in running
                              else fields[2] == 'inactive'),
                         'resident-helper' if HELPER in line else 'active-or-queued')
    if package != 'absent':
        for name in units:
            if name in running:
                running_unit(name, running[name])
                continue
            props = 'LoadState,ActiveState,UnitFileState,NeedDaemonReload,FragmentPath,DropInPaths'
            lines = _query('/usr/bin/systemctl', '--system', '--no-pager', '--all', 'show',
                           '--property=' + props, name).splitlines()
            state = dict(line.split('=', 1) for line in lines)
            _require(len(lines) == 6 and state.pop('UnitFileState') in ('static', 'disabled')
                     and state == dict(LoadState='loaded', ActiveState='inactive', NeedDaemonReload='no',
                                       FragmentPath='/' + UNIT_PATH + name, DropInPaths=''), 'unit-drift')


def running_unit(name: str, pid: int) -> None:
    scripts = {HELPER: PREFIX + '/bin/happyranch-remote-access-helper', WATCHER: SIBLINGS + 'source_watcher.py'}
    _require(pid > 1 and name in scripts, 'resident-helper')
    props = dict(LoadState='loaded', ActiveState='active', SubState='running', MainPID=str(pid),
                 UnitFileState='static', NeedDaemonReload='no', FragmentPath='/' + UNIT_PATH + name,
                 DropInPaths='')
    lines = _query('/usr/bin/systemctl', '--system', '--no-pager', '--all', 'show',
                   '--property=' + ','.join(props), name).splitlines()
    _require(len(lines) == len(props) and dict(line.split('=', 1) for line in lines) == props, 'unit-drift')
    process = _ROOT / 'proc' / str(pid)
    with (process / 'cmdline').open('rb') as command:
        _require(command.read(512) == b'/usr/bin/python3\0-I\0/' + scripts[name].encode() + b'\0'
                 and os.path.samefile(process / 'exe', _ROOT / 'usr/bin/python3'), 'resident-helper')


def _account_lookup(database, key):
    # Some NSS sources resolve named or numeric keys without enumerating them.
    try:
        rows = _query('/usr/bin/getent', database, key).splitlines()
    except subprocess.CalledProcessError as error:
        if error.returncode == 2 and error.stdout == b'':
            return []
        raise
    _require(len(rows) == 1, 'foreign-account')
    return [rows[0].split(':')]


def _accounts():
    users = [line.split(':') for line in _query('/usr/bin/getent', 'passwd').splitlines()]
    groups = [line.split(':') for line in _query('/usr/bin/getent', 'group').splitlines()]
    _require(users and groups and all(len(row) == 7 for row in users) and all(len(row) == 4 for row in groups))
    result = {}
    for name in ('happyranch', 'happyranch-headscale'):
        u, g = ([row for row in rows if row[0] == name] for rows in (users, groups))
        _require(_account_lookup('passwd', name) == u and _account_lookup('group', name) == g,
                 'foreign-account')
        if not u and not g:
            continue
        _require(len(u) == len(g) == 1, 'foreign-account')
        user, group = u[0], g[0]
        uid, gid = int(user[2]), int(user[3])
        _require(101 <= uid < 1000 and 101 <= gid < 1000 and int(group[2]) == gid
                 and group[3] in ('', name) and not any(name in other[3].split(',')
                 for other in groups if other != group)
                 and user[6] in ('/bin/false', '/usr/sbin/nologin', '/sbin/nologin')
                 and user[5] == '/nonexistent'
                 and [r for r in users if int(r[2]) == uid or int(r[3]) == gid] == u
                 and [r for r in groups if int(r[2]) == gid] == g
                 and _account_lookup('passwd', str(uid)) == u
                 and _account_lookup('group', str(gid)) == g, 'foreign-account')
        shadow = _query('/usr/bin/passwd', '-S', name).split()
        _require(len(shadow) == 7 and shadow[:2] == [name, 'L'], 'foreign-account')
        result[name] = (uid, gid)
    return result


def _consumers(accounts, *, replacing):
    # Only for replacement, identify the system Python script operand.
    # Never inspect environment, script arguments or unrelated executables.
    uids = {uid for uid, _ in accounts.values()}
    processes = _names(_ROOT / 'proc')
    _require('1' in processes)
    for name in processes:
        if not name.isdecimal() or int(name) == os.getpid():
            continue
        process = _ROOT / 'proc' / name
        status = b''
        try:
            with (process / 'status').open('rb') as stream:
                status = stream.read(65536)
                ids = re.search(rb'^Uid:\s*(\d+)\s+(\d+)\s+(\d+)\s+(\d+)$', status, re.M)
            _require(ids and not uids.intersection(map(int, ids.groups())), 'active-account')
            exe = os.readlink(process / 'exe')
        except (FileNotFoundError, ProcessLookupError):
            if replacing and process.exists():
                _require(re.search(rb'^(Kthread:\s*1$|State:\s*Z\b)', status, re.M))
            continue  # exited, zombie or kernel thread
        _require(not exe.startswith(('/' + PREFIX + '/', '/opt/happyranch/')), 'active-package')

        if replacing and exe.startswith(('/usr/bin/python3', '/bin/python3')):
            _require(re.fullmatch(r'/(usr/)?bin/python3(?:[.][0-9]+)?', exe))
            with (process / 'cmdline').open('rb', buffering=0) as stream:
                for index in range(8):
                    field = bytearray()
                    while len(field) <= 256:
                        byte = stream.read(1)
                        _require(byte)
                        if byte == b'\0':
                            break
                        field.extend(byte)
                    _require(0 < len(field) <= 256)
                    _require(b'/opt/happyranch' not in field, 'active-package')
                    if index == 0:
                        continue
                    if field in (b'-c', b'-m') or not field.startswith(b'-'):
                        break
                    _require(field in (b'-I', b'-B', b'-S', b'-s', b'-E', b'-u', b'-O', b'--'))
                else:
                    raise _Stop('unverified')
            _require(os.readlink(process / 'exe') == exe)


_FLAGS = {'--syn', '--rcheck', '--update', '--set', '--rttl', '--rsource', '--rdest'}
_MATCH = {'--dports': 'multiport', '--sports': 'multiport', '--comment': 'comment',
          '--ctstate': 'conntrack', '--state': 'state', '--limit': 'limit', '--limit-burst': 'limit',
          **{key: 'recent' for key in ('--rcheck', '--update', '--set', '--rttl', '--rsource',
                                       '--rdest', '--name', '--seconds', '--hitcount')}}
_TARGET = {'--log-prefix': 'LOG', '--log-level': 'LOG', '--reject-with': 'REJECT'}


def _operands(fields: list[str]) -> Iterator[tuple[str, str]]:
    tokens = iter(fields[2:])
    for option in tokens:
        if option in _FLAGS:
            yield option, ''
            continue
        value = next(tokens, '')
        _require(value and not value.startswith('-') and value.isprintable(), 'firewall-unverified')
        yield option, value


def _ports(value: str, multi: bool) -> bool:
    # xt_multiport has 15 slots. Each closed range consumes two.
    groups = value.split(',')
    if len(groups) > (15 if multi else 1):
        return False
    slots = 0
    for group in groups:
        if not re.fullmatch(r'[0-9]{1,5}(?::[0-9]{1,5})?', group):
            return False
        bounds = list(map(int, group.split(':')))
        slots += len(bounds)
        if not 0 <= bounds[0] <= bounds[-1] <= 65535:
            return False
    return slots <= 15


def _validate_operand(option: str, value: str, ipv6: bool, chains: set[bytes]) -> None:
    """Closed subset of stored UFW filter syntax. Unknown evidence vetoes both transitions."""
    valid = False
    if option in _FLAGS:
        valid = value == ''
    elif option == '-j':
        valid = value in ('ACCEPT', 'DROP', 'REJECT', 'RETURN', 'LOG') or value.encode() in chains
    elif option in ('-s', '-d'):
        try:
            address, slash, prefix = value.partition('/')
            valid = ('%' not in address and ip_address(address).version == (6 if ipv6 else 4)
                     and (not slash or (prefix.isdecimal() and len(prefix) <= 3
                                        and int(prefix) <= (128 if ipv6 else 32))))
        except ValueError:
            pass
    elif option in ('--dport', '--sport', '--dports', '--sports'):
        valid = _ports(value, option.endswith('s'))
    elif option in ('-i', '-o'):
        valid = bool(re.fullmatch(r'[a-zA-Z0-9_.:-]{1,15}\+?', value)) and len(value) <= 15
    elif option in ('-p', '-m'):
        names = {'tcp', 'udp', 'sctp', 'esp', 'ah', 'udplite'}
        names.update(('ipv6-icmp', 'icmpv6') if ipv6 else ('icmp',))
        if option == '-m':
            names.update(('multiport', 'conntrack', 'state', 'limit', 'recent', 'comment'))
        else:
            names.update(('all', 'gre'))
            if not ipv6:
                names.add('igmp')
        valid = value in names
    elif option in ('--ctstate', '--state'):
        valid = set(value.split(',')) <= {'INVALID', 'ESTABLISHED', 'NEW', 'RELATED', 'UNTRACKED', 'DNAT', 'SNAT'}
    elif option in ('--icmp-type', '--icmpv6-type'):
        valid = (option == ('--icmpv6-type' if ipv6 else '--icmp-type')
                 and (value in ('echo-request', 'echo-reply', 'destination-unreachable', 'time-exceeded',
                                'parameter-problem', 'any')
                      or (re.fullmatch(r'\d{1,3}(/\d{1,3})?', value) is not None
                          and all(int(part) <= 255 for part in value.split('/')))))
    elif option == '--limit':
        valid = bool(re.fullmatch(r'[1-9]\d{0,8}(/(sec(ond)?|min(ute)?|hour|day))?', value))
    elif option in ('--limit-burst', '--seconds', '--hitcount'):
        valid = value.isdecimal() and len(value) <= 10 and 0 < int(value) < 2**32
    elif option == '--log-level':
        valid = value in ('emerg', 'alert', 'crit', 'error', 'warning', 'notice', 'info', 'debug', *'01234567')
    elif option == '--reject-with':
        valid = value == 'tcp-reset' or value in (
            ('icmp6-no-route', 'icmp6-adm-prohibited', 'icmp6-addr-unreachable', 'icmp6-port-unreachable')
            if ipv6 else ('icmp-net-unreachable', 'icmp-host-unreachable', 'icmp-port-unreachable',
                          'icmp-proto-unreachable', 'icmp-net-prohibited', 'icmp-host-prohibited',
                          'icmp-admin-prohibited'))
    elif option == '--name':
        valid = bool(re.fullmatch(r'[a-zA-Z0-9_-]{1,199}', value))
    elif option in ('--log-prefix', '--comment'):
        valid = len(value) <= (29 if option == '--log-prefix' else 255)
    _require(valid, 'firewall-unverified')


def _validate_rule(fields: list[str], ipv6: bool, chains: set[bytes]) -> None:
    """Only accept complete combinations in the stored filter subset."""
    options: dict[str, str] = {}
    matches: set[str] = set()
    ports = {'tcp', 'udp', 'sctp', 'udplite'}
    reason = 'firewall-unverified'
    for option, value in _operands(fields):
        _validate_operand(option, value, ipv6, chains)
        protocol = options.get('-p')
        if option in _TARGET:
            _require(options.get('-j') == _TARGET[option], reason)
        else:
            _require('-j' not in options, reason)
        if option == '-m':
            _require(value not in matches, reason)
            if value == 'multiport':
                _require(protocol in ports, reason)
            elif value not in _MATCH.values():
                _require(value == protocol, reason)
            matches.add(value)
            continue
        _require(option not in options, reason)
        if option in _MATCH:
            _require(_MATCH[option] in matches, reason)
        if option in ('--dport', '--sport'):
            _require(protocol in ports, reason)
        elif option == '--syn' or (option == '--reject-with' and value == 'tcp-reset'):
            _require(protocol == 'tcp', reason)
        elif option in ('--icmp-type', '--icmpv6-type'):
            _require(protocol in (('ipv6-icmp', 'icmpv6') if ipv6 else ('icmp',)), reason)
        options[option] = value

    _require('-j' in options, reason)
    for match, selection in (('multiport', {'--sports', '--dports'}), ('comment', {'--comment'}),
                             ('state', {'--state'}), ('conntrack', {'--ctstate'}),
                             ('recent', {'--set', '--rcheck', '--update'})):
        if match in matches:
            _require(len(selection.intersection(options)) == 1, reason)
    if 'recent' in matches:
        _require(not {'--rsource', '--rdest'} <= options.keys(), reason)
        if '--set' in options:
            _require(not {'--seconds', '--hitcount', '--rttl'}.intersection(options), reason)


def _rules(data: bytes, ipv6: bool) -> None:
    tag = b'happyranch-home-headscale'
    _require(tag not in data.lower() and tag.hex().encode() not in data.lower(), 'firewall-residue')
    lines = [line.strip() for line in data.splitlines() if line.strip() and not line.lstrip().startswith(b'#')]
    _require(lines and lines[0] == b'*filter' and lines[-1] == b'COMMIT', 'firewall-unverified')
    prefix = b'ufw6-user-' if ipv6 else b'ufw-user-'
    chains = set()
    for line in lines[1:-1]:
        match = re.fullmatch(rb':([\w-]+) - \[\d+:\d+\]', line)
        if match:
            chain = match[1]
            _require(chain.startswith(prefix) and chain not in chains, 'firewall-unverified')
            chains.add(chain)
        else:
            # Stored UFW filter rules use option/value pairs plus a small
            # set of flags. Do not let a jump mask a truncated later option.
            _require(len(line) <= 65536, 'firewall-unverified')
            fields = shlex.split(line.decode('ascii'))
            _require(len(fields) >= 4 and fields[0] == '-A' and fields[1].encode() in chains
                     and fields.count('-j') == 1, 'firewall-unverified')
            _validate_rule(fields, ipv6, chains)
    _require(all(prefix + name in chains for name in (b'input', b'output', b'forward')), 'firewall-unverified')


def _network():
    for table in ('tcp', 'tcp6', 'udp', 'udp6'):
        with (_ROOT / 'proc/net' / table).open('rb') as stream:
            _require(b'local_address' in stream.readline(513))
            for index, line in enumerate(stream):
                fields = line.split()
                _require(index < 65536 and len(line) <= 512 and len(fields) >= 10)
                port = int(fields[1].split(b':')[1], 16)
                if table.startswith('udp') or fields[3] == b'0A':
                    _require(port not in (28443, 23478, 29090, 29443), 'occupied-port')
    with (_ROOT / 'proc/net/unix').open('rb') as stream:
        _require(b'Inode' in stream.readline(513))
        for index, line in enumerate(stream):
            _require(index < 65536 and len(line) <= 512 and len(line.split()) >= 7)
            _require(b'/run/happyranch-' not in line, 'active-or-queued')
    # UFW encodes its tuple comments as hex. Unreceipted product marks are
    # conflicts, never permission to remove anything. Untagged rules stay put.
    path = _directory('etc/ufw')
    if path is None:
        _require('ufw' not in _names(_directory('usr/sbin')), 'firewall-unverified')
    else:
        lock = None
        try:
            if 'ufw.lock' in _names(_directory('run')):
                lock = _open_fixed(_ROOT / 'run/ufw.lock')
                # The distro UFW worker uses POSIX record locks, independent of flock.
                fcntl.lockf(lock, fcntl.LOCK_SH | fcntl.LOCK_NB)
            for name in ('user.rules', 'user6.rules'):
                _rules(_file(path / name, limit=1 << 20), name == 'user6.rules')
            if lock is not None:
                _same(os.fstat(lock), (_ROOT / 'run/ufw.lock').lstat())
        finally:
            if lock is not None:
                os.close(lock)


def _effects(accounts):
    for relative in ('etc/happyranch', 'opt/happyranch', 'run/happyranch-release-verifier'):
        names = _names(_directory(relative, mode=0o755))
        if {'release-daemon.json', 'provision.json', 'daemon.token'} <= names:
            raise _Stop('retained-provision')
        _require(not names, 'partial-state')
    for relative in ('etc/credstore', 'etc/credstore.encrypted', 'run/credstore'):
        directory = _directory(relative)
        if directory is not None and relative == 'etc/credstore':
            _require(stat.S_IMODE(directory.lstat().st_mode) in (0o700, 0o755), 'foreign-path')
        _require(not any('happyranch' in n for n in _names(directory)), 'credential-residue')
    # Ubuntu may give syslog group write on var/log. Inspect names only.
    logs = _ROOT / 'var/log'
    if 'log' in _names(_directory('var')):
        info = logs.lstat()
        _require(stat.S_ISDIR(info.st_mode) and info.st_uid == _OWNER[0] and not info.st_mode & 0o002)
        _require(not _names(logs).intersection(('happyranch-connector', 'happyranch-tsnet-sidecar')),
                 'service-residue')
    for account in ('happyranch-headscale', 'happyranch-connector', 'happyranch-tsnet-sidecar'):
        owner = accounts.get('happyranch-headscale' if account == 'happyranch-headscale' else 'happyranch')
        for base in ('run/', 'var/lib/'):
            private = account == 'happyranch-headscale' or (base == 'var/lib/' and account.endswith('sidecar'))
            mode = (0o700, 0o755) if account == 'happyranch-connector' else (0o700 if private else 0o755)
            path = _directory(base + account, owner, mode)
            _require(path is None or (owner and not _names(path)), 'service-residue')


def _state(package, held, expected):
    base = _directory('var/lib')
    # The private transition already owns both exclusive descriptions.
    # Only the advisory path probes the parent with a separate description.
    if held is None and base is not None:
        probe = os.open(base, os.O_DIRECTORY | os.O_NOFOLLOW | os.O_CLOEXEC)
        try:
            fcntl.flock(probe, fcntl.LOCK_SH | fcntl.LOCK_NB)
        finally:
            os.close(probe)
    path = _directory(record.STATE)
    if path is None:
        _require(package == 'absent' and held is None, 'partial-state')
        return
    _require(stat.S_IMODE(path.lstat().st_mode) == 0o700, 'foreign-path')
    fd = os.open(path, os.O_DIRECTORY | os.O_NOFOLLOW | os.O_CLOEXEC)
    try:
        if held is None:
            fcntl.flock(fd, fcntl.LOCK_SH | fcntl.LOCK_NB)
        else:
            _require(os.path.samestat(os.fstat(held), os.fstat(fd)))
        claim = record.current(fd, _OWNER)
        if expected is not None:
            _require(claim == expected, 'source-conflict')
        elif claim is not None:
            _require(claim.phase == 'abandoned', 'source-intent')
        for name in _names(fd) - set(record.MEMBERS):
            _require(name in ('home-audit.jsonl', 'home-audit.jsonl.1'), 'activation-residue')
            # Mirror HomeAudit._file_info without importing a staged audit writer.
            info = os.stat(name, dir_fd=fd, follow_symlinks=False)
            _require(stat.S_ISREG(info.st_mode) and info.st_nlink == 1 and stat.S_IMODE(info.st_mode) == 0o600
                     and (info.st_uid, info.st_gid) == _OWNER and info.st_size <= 1 << 20, 'foreign-path')
    finally:
        os.close(fd)


def inspect(prefix, *, held=None, expected=None, resident=None):
    try:
        _require(os.geteuid() == 0)
        package = _package(prefix)
        if resident is not None:
            _require(held is not None and prefix == _ROOT / PREFIX, 'unverified')
        else:
            _services(package)
        _state(package, held, expected)
        accounts = _accounts()
        _consumers(accounts, replacing=package == 'older')
        _network()
        _effects(accounts)
        _units(package)
        if resident is not None:
            _services(package, resident)
            _state(package, held, expected)
        return 'replace-only' if package == 'older' else 'free-' + package
    except _Stop as error:
        return error.args[0]
    except record.Conflict:
        return 'source-uncertain'
    except BlockingIOError:
        return 'busy'
    except Exception:
        return 'unverified'
