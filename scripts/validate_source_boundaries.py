"""Bounded synthetic validation of the source-boundary CLI, without pytest."""

from __future__ import annotations

from pathlib import Path
import shutil
import subprocess
import sys
import tempfile


REPO = Path(__file__).resolve().parents[1]
CHECKER = REPO / "scripts/check_source_boundaries.py"
SENTINEL = "raise RuntimeError('SOURCE EXECUTED: lint must only parse')\n"
LAYERS = ("infrastructure", "orchestrator")


def write(root: Path, relative: str, text: str) -> None:
    path = root / relative
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(SENTINEL + text, encoding="utf-8")


def expect(label: str, command: list[str], code: int, fragments: tuple[str, ...] = ()) -> None:
    result = subprocess.run(command, text=True, capture_output=True, timeout=30)
    output = result.stdout + result.stderr
    if result.returncode != code or any(fragment not in output for fragment in fragments):
        raise AssertionError(f"{label}: expected exit {code} and {fragments}; "
                             f"got exit {result.returncode}\n{output}")
    print(f"{label}: exit {result.returncode} (expected)")
    if code:
        print(output.strip())


def validate_private_checkout(root: Path, command: list[str]) -> None:
    relative = "runtime/orchestrator/repo_recovery.py"
    source = """class RepoRecovery:
    def provision(self):
        clone_repo()
        def verify_private_checkout():
            if not private_git("for-each-ref", "--count=1", "--format=%(refname)"):
                return
            check_tips()
            private_git("diff", "--quiet", "HEAD", "--")
            check_source()
            _check_index_flags(clone)
        verify_private_checkout()
        check_source()
        self.delivery = "publication uncertain"
        try:
            if mounted:
                _publish(stage_fd, key, target_fd, key)
            else:
                _publish(source_fd, stage.name, target_fd, "repos" if whole else key)
        except OSError:
            raise
"""
    verify = "        verify_private_checkout()\n"
    write(root, relative, source)
    expect("no refs alone allows detached HEAD", command, 1,
           (f"{relative}:17 -> REPO001", f"{relative}:19 -> REPO001", "unborn"))
    shortcut = 'if not private_git("for-each-ref", "--count=1", "--format=%(refname)"):'
    # Vary local names independently of the production verifier.
    source = source.replace(shortcut, r'''if not private_git(
                    "for-each-ref", "--count=1", "--format=%(refname)", reject_diagnostics=True):
                head = private_git("symbolic-ref", "--quiet", "--no-recurse", "HEAD", reject_diagnostics=True)
                name = head.removeprefix(b"refs/heads/").removesuffix(b"\n")
                if not name or head != b"refs/heads/" + name + b"\n":
                    raise RecoveryConflict("invalid branch")
                check_source()
                _check_index_flags(clone, require_empty=True)
                status = private_git("-c", "core.fsmonitor=false", "status", "--porcelain=v2", "--branch",
                                     "-z", "--untracked-files=no", reject_diagnostics=True)
                headers = b"# branch.oid (initial)\0# branch.head " + name + b"\0"
                if status not in (headers, headers + b"# branch.upstream origin/" + name + b"\0"):
                    raise RecoveryConflict("not unborn")''')
    for label, before, after in (
        ("no symbolic HEAD probe", 'private_git("symbolic-ref"', 'skip("symbolic-ref"'),
        ("populated index allowed", "require_empty=True", "require_empty=False"),
        ("ignored unborn status", "if status not in", "if False and status not in"),
    ):
        write(root, relative, source.replace(before, after))
        expect(label, command, 1, ("REPO001", "unborn"))
    for label, replacement in (
        ("clone success only", ""),
        ("matching tips and quiet diff only", '        check_tips()\n        private_git("diff", "--quiet")\n'),
        ("mounted only", "        if mounted:\n    " + verify),
        ("ordinary only", "        if not mounted:\n    " + verify),
        ("ignored failure", "        try:\n    " + verify + "        except Exception:\n            pass\n"),
    ):
        write(root, relative, source.replace(verify, replacement))
        expect(label, command, 1, (f"{relative}:", "REPO001: call verify_private_checkout()",
                                    "check_source()", "before _publish"))
    write(root, relative, source.replace(verify, "") + verify)
    expect("verification after claim", command, 1, ("REPO001", "before _publish"))
    write(root, relative, source.replace("            _check_index_flags(clone)\n", ""))
    expect("incomplete verifier", command, 1, ("REPO001", "_check_index_flags(clone)"))
    write(root, relative, source.replace("            check_tips()", "            return"))
    expect("unreachable index check", command, 1, ("REPO001", "return early only for no refs"))
    write(root, relative, source.replace(verify + "        check_source()\n", verify))
    expect("missing source recheck", command, 1, ("REPO001", "check_source()"))
    for branch in ("stage_fd", "source_fd"):
        bad = source.replace(f"                _publish({branch}", "                mutate()\n"
                             f"                _publish({branch}")
        write(root, relative, bad)
        expect(f"intervening work on {branch}", command, 1, ("REPO001", "before _publish"))
    write(root, relative, source + "\ndef other():\n    clone_repo()\n    private_git('diff', '--quiet')\n")
    write(root, "runtime/orchestrator/other.py", source.replace(verify, ""))
    expect("verified claims and unrelated Git", command, 0)
    (root / relative).unlink()
    (root / "runtime/orchestrator/other.py").unlink()


def validate_subthread_pump(root: Path, command: list[str]) -> None:
    relative = "runtime/daemon/subthread_exchange.py"
    pump = """class Prepared:
    def _exchange(self):
        with io.release():
            page = self.attempt._read_page(cursor)
class _Pipes:
    def release(self):
        with self.prepared._gate():
            if not poll.poll(0):
                self._check_deadlines()
                yield
    def send(self):
        with self.release(frame, data, writing=True):
            try:
                written = os.write(self.writer, view)
            except BlockingIOError:
                return
            self._renew()
    def _renew(self):
        self.idle = self._check_deadlines() + 10
    def _line(self):
        self._renew()
    def _check_deadlines(self):
        require(time() < self.prepared.work_deadline)
        sample = monotonic()
        require(sample < min(self.idle, self.prepared.deadline, self.prepared.grant_expires))
        return sample
"""
    bad = (pump.replace("io.release()", "io._wait()")
           .replace("self.release(frame, data, writing=True)", "self.prepared._gate()")
           .replace("self._check_deadlines()\n", "self.prepared._live()\n")
           .replace("self._renew()", "self.idle = monotonic() + 10")
           .replace("self._check_deadlines() +", "monotonic() +"))
    write(root, relative, bad)
    expect("unguarded pump", command, 1, tuple(
        f"{relative}:{line} -> PUMP001: {fix}" for line, fix in (
            (5, "read the page"), (11, "check all deadlines"), (15, "write each fragment"),
            (18, "renew idle"), (20, "renew idle"), (22, "renew idle"))))
    write(root, relative, pump.replace(", self.prepared.grant_expires", ""))
    expect("missing final grant check", command, 1,
           (f"{relative}:23 -> PUMP001: compare wall work",))
    write(root, relative, pump)
    expect("guarded pump", command, 0)
    (root / relative).unlink()


def validate_asyncio_calls(root: Path, command: list[str]) -> None:
    """Observe the real CLI across source roots, aliases and callable bodies."""
    bad = "import asyncio\nloop = asyncio.get_event_loop()\n"
    fixed = "import asyncio\nasync def work():\n    return asyncio.get_running_loop()\n"
    for directory in ("runtime/daemon", "cli", "tests", "scripts", "app", "deploy",
                      "packaging", "labs", "e2e", "new_source", ".github", ""):
        relative = f"{directory}/asyncio_probe.py".lstrip("/")
        write(root, relative, bad)
        expect(f"asyncio coverage {relative}", command, 1,
               (f"{relative}:3", "ASYNC001", "get_running_loop()", "asyncio.run()"))
        write(root, relative, fixed)
        expect(f"asyncio fixed {relative}", command, 0)
        (root / relative).unlink()

    relative = "scripts/asyncio_probe.py"
    for label, text, lines in (
        ("module alias and callable bodies",
         "import asyncio as aio\n"
         "def sync():\n    return aio.get_event_loop()\n"
         "async def async_call():\n    return aio.get_event_loop()\n"
         "class AtImport:\n    loop = aio.get_event_loop()\n"
         "lazy = lambda: aio.get_event_loop()\n", (4, 6, 8, 9)),
        ("from import aliases",
         "from asyncio import get_event_loop as current\n"
         "from asyncio import get_event_loop\n"
         "current()\nget_event_loop()\n", (4, 5)),
        ("local import and defaults",
         "import asyncio\n"
         "def local():\n    from asyncio import get_event_loop as current\n    return current()\n"
         "def default(loop=asyncio.get_event_loop()):\n    pass\n", (5, 6)),
        ("method global and comprehension iterable",
         "import asyncio.events\n"
         "class Holder:\n    asyncio = object()\n"
         "    def method(self):\n        return asyncio.get_event_loop()\n"
         "values = [x for x in asyncio.get_event_loop()]\n", (6, 7)),
    ):
        write(root, relative, text)
        expect(f"asyncio {label}", command, 1,
               tuple(f"{relative}:{line} -> ASYNC001" for line in lines))
    for label, text, code in (
        ('exception_binding_shadow_ok',
         "import asyncio\n"
         "class LocalError(Exception):\n"
         "    def get_event_loop(self): return \"local\"\n"
         "def work():\n"
         "    try:\n"
         "        raise LocalError()\n"
         "    except LocalError as asyncio:\n"
         "        return asyncio.get_event_loop()\n"
         "assert work() == \"local\"\n", 0),
        ('match_capture_shadow_ok',
         "import asyncio\n"
         "class Local:\n"
         "    def get_event_loop(self): return \"local\"\n"
         "def work(value):\n"
         "    match value:\n"
         "        case asyncio:\n"
         "            return asyncio.get_event_loop()\n"
         "assert work(Local()) == \"local\"\n", 0),
        ('from_exception_shadow_ok',
         "from asyncio import get_event_loop as current\n"
         "class LocalError(Exception):\n"
         "    def __call__(self): return \"local\"\n"
         "def work():\n"
         "    try:\n"
         "        raise LocalError()\n"
         "    except LocalError as current:\n"
         "        return current()\n"
         "assert work() == \"local\"\n", 0),
        ('submodule_alias_bad',
         "import asyncio.events as events\n"
         "events.get_event_loop()\n", 1),
        ('submodule_from_import_bad',
         "from asyncio.events import get_event_loop\n"
         "get_event_loop()\n", 1),
        ('import_events_bad',
         "from asyncio import events\n"
         "events.get_event_loop()\n", 1),
        ('match_star_capture_shadow_ok',
         "import asyncio\n"
         "def work(value):\n"
         "    match value:\n"
         "        case [*asyncio]:\n"
         "            return asyncio.get_event_loop()\n", 0),
        ('match_mapping_rest_shadow_ok',
         "import asyncio\n"
         "def work(value):\n"
         "    match value:\n"
         "        case {**asyncio}:\n"
         "            return asyncio.get_event_loop()\n", 0),
        ('match_nested_capture_shadow_ok',
         "import asyncio\n"
         "def work(value):\n"
         "    match value:\n"
         "        case {\"key\": [asyncio]}:\n"
         "            return asyncio.get_event_loop()\n", 0),
    ):
        write(root, relative, text)
        fragments = ((f"{relative}:3 -> ASYNC001", "get_running_loop()", "asyncio.run()")
                     if code else ())
        expect(f"asyncio {label}", command, code, fragments)
    write(root, relative,
          "import asyncio\n"
          "def shadow(asyncio):\n    return asyncio.get_event_loop()\n"
          "def local_shadow():\n    asyncio = object()\n    return asyncio.get_event_loop()\n"
          "values = [asyncio.get_event_loop() for asyncio in []]\n"
          "class Other:\n    def get_event_loop(self):\n        return None\n"
          "Other().get_event_loop()\n"
          "text = 'asyncio.get_event_loop()'\n"
          "async def running():\n    return asyncio.get_running_loop()\n"
          "asyncio.run(running())\n")
    expect("asyncio fixed, unrelated and shadowed names", command, 0)
    (root / relative).unlink()
    write(root, "cli/invalid.py", "if :\n")
    expect("asyncio refuses parse failure outside boundary layers", command, 2,
           ("cannot read/parse cli/invalid.py",))
    (root / "cli/invalid.py").unlink()
    (root / "cli/linked").symlink_to(root / "runtime", target_is_directory=True)
    expect("asyncio refuses directory link outside boundary layers", command, 2,
           ("directory symlink in scan root",))
    (root / "cli/linked").unlink()
    for directory in (".venv", "node_modules", ".claude/worktrees/task", "output", "repos",
                      "web/node_modules", "web/dist", "web/dist-connection"):
        write(root, f"{directory}/asyncio_probe.py", bad)
    expect("asyncio excludes dependency and task artifacts", command, 0)


def validate_home_ownership(root: Path, command: list[str]) -> None:
    firewall = "runtime/remote_access/home_firewall.py"
    inventory = "runtime/remote_access/source_inventory.py"
    refresh = "runtime/remote_access/home_address_refresh.py"
    write(root, firewall, "def _ufw():\n    _check_release()\n    read()\n    p = subprocess.Popen((_WORKER,))\n"
          "_WORKER = \"runpy.run_path('/usr/sbin/ufw', run_name='__main__')\"\n")
    write(root, refresh, "home_firewall._ufw('remove', network, ip, index)\n"
          "subprocess.run(('/usr/sbin/ufw', 'delete'))\n")
    write(root, inventory, "def _rules(data, ipv6):\n    for option, value in _operands(fields):\n"
          "        _require(value, 'firewall-unverified')\n")
    expect("unchecked Home dispatch and operands", command, 1, (
        f"{firewall}:5 -> HOME001", f"{firewall}:6 -> HOME001", f"{refresh}:2 -> HOME001",
        f"{refresh}:3 -> HOME001", f"{inventory}:2 -> HOME002", "_check_release()", "_validate_operand"))
    write(root, firewall, "def _ufw():\n    _check_release()\n    p = subprocess.Popen((_WORKER,))\n"
          "_WORKER = \"check_owner()\\ncheck_deadline()\\nrunpy.run_path('/usr/sbin/ufw', run_name='__main__')\"\n")
    write(root, refresh, "home_firewall._ufw('remove', network, ip, index, custody_fd=self.directory)\n")
    installer = "runtime/remote_access/installer.py"
    helper = "runtime/remote_access/remote_access_helper.py"
    backend = "runtime/remote_access/home_activation_backend.py"
    typed = ("def _validate_rule(fields, ipv6, chains):\n"
             "    for option, value in _operands(fields):\n"
             "        _validate_operand(option, value, ipv6, chains)\n")
    write(root, inventory, "def _rules(data, ipv6):\n    for option, value in _operands(fields):\n"
          "        _validate_operand(option, value, ipv6, chains)\n"
          + typed.replace("_validate_operand(option, value, ipv6, chains)", "pass"))
    write(root, installer, "def _pin_release():\n    pass\n"
          "def create_state():\n    fd = os.open(stage)\n    self._rename_provision_entry(base, stage, name)\n"
          "def _rename_provision_entry():\n    _check_release()\n    if rename(parent, src, parent, dst, 1): pass\n")
    write(root, helper, "def _emit_enable_terminal():\n    self.audit.check_owner()\n    read()\n"
          "    budget.remaining()\n    self.connection.emit_signal()\n")
    write(root, backend, "def helper_main():\n    return hold_refresh(io, deadline, refresh)\n")
    expect("disconnected Home checks", command, 1, (
        f"{inventory}:2 -> HOME002", f"{inventory}:5 -> HOME002", f"{installer}:2 -> HOME003",
        f"{installer}:6 -> HOME004", f"{installer}:9 -> HOME004",
        f"{helper}:6 -> HOME003", f"{backend}:3 -> HOME003", "_validate_rule", "stage_fd",
        "_check_admission", "_admitted_operation", "check_owner"))
    write(root, inventory, "def _rules(data, ipv6):\n    _validate_rule(fields, ipv6, chains)\n" + typed)
    write(root, installer, "def _pin_release():\n    source_record._check_admission(identity, epoch)\n"
          "def create_state():\n    fd = self._open_new_stage(base, stage, stack)\n"
          "    self._rename_provision_entry(base, stage, name, stage_fd=fd)\n"
          "def _rename_provision_entry():\n    _check_release()\n    if stage_fd is not None:\n"
          "        if not os.path.samestat(os.fstat(stage_fd), os.stat(source, dir_fd=parent, follow_symlinks=False)):\n"
          "            raise InstallerError()\n    if rename(parent, src, parent, dst, 1): pass\n")
    write(root, helper, "def _emit_enable_terminal():\n    self.audit.check_owner()\n"
          "    budget.remaining()\n    self.connection.emit_signal()\n")
    write(root, backend, "def helper_main():\n    with _admitted_operation(request):\n"
          "        return hold_refresh(io, deadline, refresh)\n")
    expect("checked Home dispatch, ownership and rules", command, 0)
    issuer = "runtime/remote_access/invite_issuer.py"
    invites = "runtime/remote_access/helper_invite_backend.py"
    prefix = ("def _reply():\n    reply.set_body(body)\n    if before_send is not None:\n"
              "        before_send()\n    self.connection.send_message(reply, flags)\n"
              "def _run_issue_invite():\n    def before_send():\n"
              "        before_commit()\n        _helper_invite.validate_issued(frame)\n"
              "        if self._uid(capture.sender) != capture.uid:\n            raise Refused('disconnected')\n"
              "        self.audit.check_owner()\n")
    reply = "    self._reply(capture.message, frame, before_send=before_send)\n"
    unsafe = ("        operation.budget.remaining()\n"
              "        if self.cancelled or self.inflight is not capture or time.time() >= frame['expires_at']:\n"
              "            raise Refused('unavailable')\n        reply_attempted = True\n")
    blocked = ("def _owner_changed():\n    name, old, new = parameters.unpack()\n"
               "    if name.startswith(':') and old and not new:\n"
               "        with self.lock:\n            self._cancel('disconnected')\n")
    write(root, helper, blocked + prefix + unsafe + reply)
    expect("loss blocked behind invite dispatch", command, 1, (
        f"{helper}:2 -> HOME003", f"{helper}:13 -> HOME003", "publish", "attempt"))
    loss = ("def _owner_changed():\n    capture = self.inflight\n    name, old, new = parameters.unpack()\n"
            "    if name.startswith(':') and old and not new:\n"
            "        matches = isinstance(capture, (Capture, _helper_lifecycle.LifecycleCapture))"
            " and capture.sender == name\n"
            "        if matches and capture.method == 'IssueInvite':\n"
            "            with self._invite_lock:\n                if self.inflight is capture:\n"
            "                    self._lost_invite = capture\n"
            "        with self.lock:\n            self.cursors.pop(name, None)\n"
            "            if matches and self.inflight is capture:\n                self._cancel('disconnected')\n")
    send = prefix + (
        "        with self._invite_lock:\n            operation.budget.remaining()\n"
        "            if (self._lost_invite is capture or self.cancelled or self.inflight is not capture"
        " or time.time() >= frame['expires_at']):\n"
        "                raise Refused('unavailable')\n            reply_attempted = True\n") + reply
    write(root, helper, send.replace("    reply.set_body(body)\n", "").replace(
          "    self.connection", "    reply.set_body(body)\n    self.connection").replace(
          "operation.budget.remaining()", "read()").replace(", before_send=before_send", ""))
    composition = ("def _issue():\n    issuer = HomeInviteIssuer(refresh_lineage=self._lineage(), "
                   "check_admission=self._issuer_guard(deadline))\n")
    write(root, invites, composition.replace(", check_admission=self._issuer_guard(deadline)", ""))
    writes = ("def _locked():\n    self._check_owner(parent)\n    fd = os.open('invite-issuer.lock', flags)\n"
              "def _write():\n    self._check_owner(parent)\n    fd = os.open('invite-issuer.pending', flags)\n"
              "    os.fsync(fd)\n    self._check_owner(parent)\n    os.replace('invite-issuer.pending', journal)\n")
    write(root, issuer, writes.replace("self._check_owner(parent)", "read()"))
    expect("invite admission lost before use", command, 1, (
        f"{helper}:6 -> HOME003", f"{helper}:8 -> HOME003", f"{helper}:19 -> HOME003",
        f"{invites}:3 -> HOME003", f"{issuer}:4 -> HOME003", f"{issuer}:7 -> HOME003",
        f"{issuer}:10 -> HOME003", "before_send", "_issuer_guard", "_check_owner(parent)"))
    write(root, helper, send.replace("with self._invite_lock:", "with self.lock:") +
          loss.replace("with self._invite_lock:", "with self.lock:"))
    write(root, invites, composition + composition.replace("_issue(", "_recover("))
    write(root, issuer, writes)
    expect("mutation lock cannot serialize loss", command, 1, (
        f"{helper}:8 -> HOME003", f"{helper}:20 -> HOME003", "publish", "attempt"))
    write(root, helper, send + loss)
    expect("guarded invite dispatch and journal", command, 0)
    for relative in (firewall, inventory, refresh, installer, helper, backend, issuer, invites):
        (root / relative).unlink()


def main() -> int:
    with tempfile.TemporaryDirectory(prefix="source-boundary-validation-") as temp:
        root = Path(temp)
        command = [sys.executable, str(CHECKER), "--source-root", str(root)]
        for layer in LAYERS:
            write(root, f"runtime/{layer}/probe.py", "import runtime.models\n")
        expect("source-only baseline", command, 0, ("2 Python files parsed",))
        validate_home_ownership(root, command)
        validate_asyncio_calls(root, command)
        for layer in LAYERS:
            relative = f"runtime/{layer}/probe.py"
            write(root, relative,
                  "import runtime.daemon, runtime.daemon.alpha as a\n"
                  "from runtime.daemon import beta as b, gamma\n"
                  "from runtime.daemon import *\n"
                  "from runtime.daemon.delta import one as first, two\n")
            expect(f"{layer} import forms", command, 1, tuple(
                f"{relative}:{line} -> {target}" for line, target in (
                    (2, "runtime.daemon"), (2, "runtime.daemon.alpha"),
                    (3, "runtime.daemon.beta"), (3, "runtime.daemon.gamma"),
                    (4, "runtime.daemon.*"), (5, "runtime.daemon.delta"))))
            write(root, relative, "import runtime.models\n")

        for relative in ("runtime/infrastructure/repos/probe.py",
                         "runtime/orchestrator/build/probe.py"):
            write(root, relative, "import runtime.daemon\n")
            expect(f"nested source import boundary {relative}", command, 1,
                   (f"{relative}:2 -> runtime.daemon",))
            write(root, relative, "import asyncio\nasyncio.get_event_loop()\n")
            expect(f"nested source asyncio boundary {relative}", command, 1,
                   (f"{relative}:3 -> ASYNC001", "get_running_loop()", "asyncio.run()"))
            (root / relative).unlink()
            (root / relative).parent.rmdir()

        relative = "runtime/orchestrator/probe.py"
        write(root, relative,
              "if False:\n    import runtime.daemon.conditional\n"
              "class AtImport:\n    from runtime.daemon.class_body import value\n"
              "try:\n    import runtime.daemon.try_body\nexcept Exception:\n    pass\n"
              "for item in []:\n    import runtime.daemon.loop\n")
        expect("ordinary flow and class bodies", command, 1, tuple(
            f"{relative}:{line} -> runtime.daemon.{target}" for line, target in (
                (3, "conditional"), (5, "class_body"), (7, "try_body"), (11, "loop"))))
        for guard in ("TYPE_CHECKING", "TC", "typing.TYPE_CHECKING", "t.TYPE_CHECKING"):
            imports = ("from typing import TYPE_CHECKING as TC\n"
                       "import typing as t\n")
            write(root, relative, imports + f"if {guard}:\n    import runtime.daemon.type_only\n"
                  "def lazy():\n    import runtime.daemon.sync\n"
                  "async def lazy_async():\n    from runtime.daemon import async_local\n"
                  "lazy_lambda = lambda: __import__('runtime.daemon.dynamic')\n")
            expect(f"{guard} and callable exceptions", command, 0)
            write(root, relative, imports + f"if {guard}:\n    import runtime.daemon.type_only\n"
                  "else:\n    import runtime.daemon.else_body\n")
            expect(f"{guard} else", command, 1,
                   (f"{relative}:7 -> runtime.daemon.else_body",))

        write(root, relative,
              "import runtime.models\nfrom runtime.infrastructure import database\n"
              "from ..daemon import relative_unresolved\n"
              "__import__('runtime.daemon.dynamic_unresolved')\n")
        write(root, "runtime/daemon/outside.py", "import runtime.daemon.outside\n")
        expect("other imports, outside layer and static limits", command, 0)
        validate_private_checkout(root, command)
        validate_subthread_pump(root, command)
        expect("nonexistent source root", command[:-1] + [str(root / "missing")], 2,
               ("source root is not a directory",))
        expect("file source root", command[:-1] + [str(root / relative)], 2,
               ("source root is not a directory",))
        write(root, relative, "if :\n")
        expect("parse failure", command, 2, (f"cannot read/parse {relative}",))
        (root / relative).write_bytes(b"\xff")
        expect("decode failure", command, 2, (f"cannot read/parse {relative}",))
        (root / relative).unlink()
        (root / relative).symlink_to(root / "unreadable-missing-target")
        expect("read failure", command, 2, (f"cannot read/parse {relative}",))
        (root / relative).unlink()
        expect("empty scan root", command, 2, ("scan root has no Python sources",))
        (root / "runtime/orchestrator").rmdir()
        expect("missing scan root", command, 2, ("missing or invalid scan root",))

        write(root, relative, "import runtime.daemon.gate_rejection\n")
        expect("actual local boundary-lint target", ["bash", str(REPO / "scripts/local_ci.sh"),
               "boundary-lint", "--source-root", str(root)], 1,
               (f"{relative}:2 -> runtime.daemon.gate_rejection",))
        # Exercise the real all dispatcher with its exact wrapper bytes in an
        # isolated layout. Rejection must stop it before any npm/product work.
        (root / "scripts").mkdir(exist_ok=True)
        for name in ("local_ci.sh", "check_source_boundaries.py", "validate_source_boundaries.py"):
            shutil.copyfile(REPO / "scripts" / name, root / "scripts" / name)
        expect("all propagates lint rejection", ["bash", str(root / "scripts/local_ci.sh"), "all"],
               1, (f"{relative}:2 -> runtime.daemon.gate_rejection",))
        expect("python target stays retired", ["bash", str(REPO / "scripts/local_ci.sh"), "python"],
               2, ("RETIRED",))
        write(root, relative, "import runtime.models\n")
        expect("restored clean synthetic baseline", command, 0)
    print("Source boundary CLI synthetic validation PASS")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
