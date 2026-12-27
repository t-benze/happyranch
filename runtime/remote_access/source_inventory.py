"""Advisory and under-flock Home inventory. Only fixed, read-only native queries."""
from __future__ import annotations

import fcntl
import hashlib
import json
import os
import re
import stat
import subprocess
from pathlib import Path

if __package__:
    from . import source_record as record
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
         SIBLINGS + 'happyranch-home-admin', SIBLINGS + 'remote_access_helper.py',
         WORKER + 'home_activation_backend.py', WORKER + 'installer.py', WORKER + 'route_policy.json')
NEW = (PREFIX + '/bin/source-home-inspect', SIBLINGS + 'source_inventory.py',
       SIBLINGS + 'source_record.py', WORKER + 'source_ownership.py',
       WORKER + 'source_inventory.py', WORKER + 'source_record.py')


class _Stop(Exception):
    pass


def _require(condition, state='unverified'):
    if not condition:
        raise _Stop(state)


def _query(*command):
    result = subprocess.run(command, cwd='/', env={'LC_ALL': 'C', 'PATH': '/usr/sbin:/usr/bin:/sbin:/bin'},
                            stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                            stderr=subprocess.DEVNULL, timeout=4, check=True)
    _require(len(result.stdout) <= 4 * 1024 * 1024)
    return result.stdout.decode()


def _file(path, *, digest=None, mode=None):
    # Never follow an installed override or read arbitrary configuration contents.
    parents = list(path.parents)
    if _ROOT in parents:
        parents = parents[:parents.index(_ROOT)]
    for parent in reversed(parents):
        info = parent.lstat()
        _require(stat.S_ISDIR(info.st_mode) and info.st_uid == _OWNER[0] and not info.st_mode & 0o022)
    fd = os.open(path, os.O_RDONLY | os.O_CLOEXEC | os.O_NOFOLLOW | os.O_NONBLOCK)
    try:
        info = os.fstat(fd)
        _require(stat.S_ISREG(info.st_mode) and info.st_nlink == 1 and info.st_uid == _OWNER[0]
                 and not info.st_mode & 0o022 and (mode is None or stat.S_IMODE(info.st_mode) == mode))
        _require(info.st_size <= (256 << 20 if digest else 4 << 20))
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
        after = path.lstat()
        _require(info[:7] == after[:7] and info.st_ctime_ns == after.st_ctime_ns)
        return result.hexdigest() if digest else bytes(result)
    finally:
        os.close(fd)


def _directory(relative, owner=None):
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
        _require(_file(prefix.parent.parent / name, digest='sha256', mode=mode) == digest,
                 'mixed-package')
    staged = _file(prefix / 'build-info.json')
    _require(re.fullmatch('[a-f0-9]{40}', json.loads(staged)['source_sha'])
             and _file(prefix.parent.parent / 'usr/share/doc/happyranch/build-info.json') == staged,
             'mixed-package')
    _require(os.readlink(prefix / 'python/bin/python3') == 'python3.12', 'mixed-package')
    rows = _query('/usr/bin/dpkg-query', '-W', '-f=${Package} ${db:Status-Status} ${Version}\\n').splitlines()
    _require(rows and all(len(line.split()) in (2, 3) for line in rows))
    installed = [line.split()[1:] for line in rows if line.split()[0] == 'happyranch']
    if not installed:
        _require(_directory(PREFIX) is None, 'partial-package')
        for name in FIXED:
            parent = _directory(str(Path(name).parent))
            _require(Path(name).name not in _names(parent), 'partial-package')
        return 'absent'
    _require(len(installed) == 1 and installed[0][0] == 'installed', 'partial-package')
    _require(os.readlink(_ROOT / PREFIX / 'python/bin/python3') == 'python3.12', 'mixed-package')
    version = installed[0][1]
    if version != spec['version']:
        # No execution of installed code. Only a strictly older, intact Debian
        # payload can be a candidate for separate replacement.
        _require(re.fullmatch(r'[0-9][a-zA-Z0-9.+:~-]*', version))
        _query('/usr/bin/dpkg', '--compare-versions', version, 'lt', spec['version'])
        sums = _file(_ROOT / 'var/lib/dpkg/info/happyranch.md5sums').decode().splitlines()
        old = {line[34:]: line[:32] for line in sums}
        _require(len(old) == len(sums) and set(FIXED) <= old.keys(), 'mixed-package')
        for name in (*FIXED, *NEW):
            if name in old:
                _require(_file(_ROOT / name, digest='md5') == old[name], 'mixed-package')
            else:
                _require(Path(name).name not in _names(_directory(str(Path(name).parent))), 'mixed-package')
        for base in (SIBLINGS, WORKER):
            for name in _names(_directory(base)):
                if name.endswith(('.py', '.pyc', '.so')):
                    _require(old.get(base + name) == _file(_ROOT / base / name, digest='md5'), 'mixed-package')
        return 'older'
    _require(_file(_ROOT / PREFIX / MANIFEST) == expected, 'mixed-package')
    if prefix != _ROOT / PREFIX:
        for name, (mode, digest) in members.items():
            _require(_file(_ROOT / name, digest='sha256', mode=mode) == digest, 'mixed-package')
    for base in (WORKER, SIBLINGS):
        _require(all(base + n in members for n in _names(_directory(base))
                     if n.endswith(('.py', '.pyc', '.so'))), 'mixed-package')
    return 'matching'


def _units(package):
    allowed = {UNIT_PATH + name for name in INERT} if package != 'absent' else set()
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
    for relative in paths:
        path = _directory(relative)
        for name in _names(path):
            if relative + '/' + name in allowed:
                continue
            _require(name not in MANAGED and 'happyranch' not in name.lower(), 'unit-residue')
            entry = path / name
            if stat.S_ISLNK(entry.lstat().st_mode):
                _require('happyranch' not in os.readlink(entry).lower(), 'unit-residue')
            elif name.endswith(('.wants', '.requires', '.upholds')):
                for link in _names(_directory(relative + '/' + name)):
                    _require('happyranch' not in link.lower() and
                             'happyranch' not in os.readlink(entry / link).lower(), 'unit-residue')
    for path in ('etc/dbus-1/system-services', 'usr/local/share/dbus-1/system-services',
                 'etc/dbus-1/system.d', 'usr/share/dbus-1/system-services', 'usr/share/dbus-1/system.d'):
        for name in _names(_directory(path)):
            _require('happyranch' not in name.lower() or
                     (package != 'absent' and path + '/' + name in REGISTRATION), 'mixed-package')


def _services(package):
    # Query the bus daemon itself. Never call the activatable Home name.
    _require(_query('/usr/bin/busctl', '--system', '--auto-start=no', 'call',
                    'org.freedesktop.DBus', '/org/freedesktop/DBus', 'org.freedesktop.DBus',
                    'NameHasOwner', 's', BUS).strip() == 'b false', 'resident-helper')
    for command in ('list-jobs', 'list-units'):
        lines = _query('/usr/bin/systemctl', '--system', '--no-pager', '--plain', '--no-legend',
                       '--all', command).splitlines()
        for line in lines:
            if 'happyranch' in line.lower():
                fields = line.split()
                _require(package != 'absent' and command != 'list-jobs' and len(fields) >= 4
                         and fields[0] in INERT and fields[1:3] == ['loaded', 'inactive'],
                         'resident-helper' if HELPER in line else 'active-or-queued')
    if package != 'absent':
        for name in INERT:
            props = 'LoadState,ActiveState,UnitFileState,NeedDaemonReload,FragmentPath,DropInPaths'
            lines = _query('/usr/bin/systemctl', '--system', '--no-pager', '--all', 'show',
                           '--property=' + props, name).splitlines()
            state = dict(line.split('=', 1) for line in lines)
            _require(len(lines) == 6 and state.pop('UnitFileState') in ('static', 'disabled')
                     and state == dict(LoadState='loaded', ActiveState='inactive', NeedDaemonReload='no',
                                       FragmentPath='/' + UNIT_PATH + name, DropInPaths=''), 'unit-drift')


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


def _consumers(accounts):
    # No argv, environ, credential, or process-memory reads.
    uids = {uid for uid, _ in accounts.values()}
    processes = _names(_ROOT / 'proc')
    _require('1' in processes)
    for name in processes:
        if not name.isdecimal() or int(name) == os.getpid():
            continue
        process = _ROOT / 'proc' / name
        try:
            with (process / 'status').open('rb') as stream:
                ids = re.search(rb'^Uid:\s*(\d+)\s+(\d+)\s+(\d+)\s+(\d+)$', stream.read(65536), re.M)
            _require(ids and not uids.intersection(map(int, ids.groups())), 'active-account')
            exe = os.readlink(process / 'exe')
        except (FileNotFoundError, ProcessLookupError):
            continue  # exited, zombie or kernel thread
        _require(not exe.startswith(('/' + PREFIX + '/', '/opt/happyranch/')), 'active-package')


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
                lock = os.open(_ROOT / 'run/ufw.lock', os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
                info = os.fstat(lock)
                _require(stat.S_ISREG(info.st_mode) and info.st_uid == _OWNER[0] and info.st_nlink == 1
                         and not info.st_mode & 0o022,
                         'firewall-unverified')
                # The distro UFW worker uses POSIX record locks, independent of flock.
                fcntl.lockf(lock, fcntl.LOCK_SH | fcntl.LOCK_NB)
            for name in ('user.rules', 'user6.rules'):
                data = _file(path / name).lower()
                tag = b'happyranch-home-headscale'
                _require(tag not in data and tag.hex().encode() not in data, 'firewall-residue')
                _require(b'*filter' in data and b'commit' in data, 'firewall-unverified')
        finally:
            if lock is not None:
                os.close(lock)


def _effects(accounts):
    for relative in ('etc/happyranch', 'opt/happyranch', 'run/happyranch-release-verifier'):
        names = _names(_directory(relative))
        if {'release-daemon.json', 'provision.json', 'daemon.token'} <= names:
            raise _Stop('retained-provision')
        _require(not names, 'partial-state')
    for relative in ('etc/credstore', 'etc/credstore.encrypted', 'run/credstore'):
        _require(not any('happyranch' in n for n in _names(_directory(relative))), 'credential-residue')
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
            path = _directory(base + account, owner)
            _require(path is None or (owner and not _names(path)), 'service-residue')


def _state(package, held, expected):
    base = _directory('var/lib')
    if base is not None:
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
            info = os.stat(name, dir_fd=fd, follow_symlinks=False)
            _require(stat.S_ISREG(info.st_mode) and info.st_nlink == 1 and stat.S_IMODE(info.st_mode) == 0o600
                     and (info.st_uid, info.st_gid) == _OWNER, 'foreign-path')
    finally:
        os.close(fd)


def inspect(prefix, *, held=None, expected=None):
    try:
        _require(os.geteuid() == 0)
        package = _package(prefix)
        _services(package)
        _state(package, held, expected)
        accounts = _accounts()
        _consumers(accounts)
        _network()
        _effects(accounts)
        _units(package)
        return 'replace-only' if package == 'older' else 'free-' + package
    except _Stop as error:
        return error.args[0]
    except record.Conflict:
        return 'source-uncertain'
    except BlockingIOError:
        return 'busy'
    except Exception:
        return 'unverified'
