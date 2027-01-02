"""Source-only lint for lower-layer imports and unsafe Python API calls."""

from __future__ import annotations

import argparse
import ast
import os
from pathlib import Path
import sys


SCANNED_DIRS = ("runtime/infrastructure", "runtime/orchestrator")
# These artifact names are excluded only at the source root, never in packages.
SOURCE_EXCLUDED_DIRS = {
    ".git", ".claude", ".agents", ".codex", ".happyranch", ".worktrees",
    ".venv", "venv", "env", "node_modules", "__pycache__", "build", "dist",
    "dist-connection", "output", "repos", "_pyi_hooks",
}
SOURCE_EXCLUDED_PATHS = {"web/node_modules", "web/dist", "web/dist-connection"}
ASYNCIO_FIX = (
    "use asyncio.get_running_loop() inside a coroutine or asyncio.run() at a "
    "synchronous entry point; implicit get_event_loop() lookup is unsafe on Python 3.12+"
)


class ImportBindings(ast.NodeVisitor):
    """Collect explicit imports and shadowing in one lexical scope, not dataflow."""

    def __init__(self) -> None:
        self.names: dict[str, str | None] = {}

    def bind(self, name: str, target: str | None = None) -> None:
        if name in self.names and self.names[name] != target:
            target = None  # Rebound names cannot be resolved syntactically.
        self.names[name] = target

    def visit_Import(self, node: ast.Import) -> None:
        for alias in node.names:
            self.bind(alias.asname or alias.name.split(".")[0],
                      "asyncio.events" if alias.name == "asyncio.events" and alias.asname else
                      "asyncio" if alias.name == "asyncio" or (
                          alias.name.startswith("asyncio.") and alias.asname is None) else None)

    def visit_ImportFrom(self, node: ast.ImportFrom) -> None:
        for alias in node.names:
            self.bind(alias.asname or alias.name,
                      f"{node.module}.{alias.name}" if node.level == 0 and node.module in (
                          "asyncio", "asyncio.events") else None)

    def visit_Name(self, node: ast.Name) -> None:
        if isinstance(node.ctx, (ast.Store, ast.Del)):
            self.bind(node.id)

    def visit_ExceptHandler(self, node: ast.ExceptHandler) -> None:
        if node.name is not None:
            self.bind(node.name)
        self.generic_visit(node)

    def visit_MatchAs(self, node: ast.MatchAs | ast.MatchStar) -> None:
        if node.name is not None:
            self.bind(node.name)
        self.generic_visit(node)

    visit_MatchStar = visit_MatchAs

    def visit_MatchMapping(self, node: ast.MatchMapping) -> None:
        if node.rest is not None:
            self.bind(node.rest)
        self.generic_visit(node)

    def visit_FunctionDef(self, node: ast.FunctionDef | ast.AsyncFunctionDef | ast.ClassDef) -> None:
        self.bind(node.name)

    visit_AsyncFunctionDef = visit_FunctionDef
    visit_ClassDef = visit_FunctionDef

    def visit_Lambda(self, node: ast.Lambda) -> None:
        pass

    def visit_ListComp(self, node: ast.AST) -> None:
        pass  # Comprehension targets belong to their own scope.

    visit_SetComp = visit_ListComp
    visit_DictComp = visit_ListComp
    visit_GeneratorExp = visit_ListComp


class AsyncioCalls(ast.NodeVisitor):
    """Resolve explicit asyncio import aliases; never import inspected code."""

    def __init__(self) -> None:
        self.scopes: list[tuple[bool, dict[str, str | None]]] = []
        self.lines: list[int] = []

    def visit_scope(self, body: list[ast.stmt] | list[ast.expr], *,
                    class_body: bool = False, args: ast.arguments | None = None) -> None:
        bindings = ImportBindings()
        for statement in body:
            bindings.visit(statement)
        if args is not None:
            for arg in (*args.posonlyargs, *args.args, *args.kwonlyargs, args.vararg, args.kwarg):
                if arg is not None:
                    bindings.bind(arg.arg)
        self.scopes.append((class_body, bindings.names))
        for statement in body:
            self.visit(statement)
        self.scopes.pop()

    def visit_Module(self, node: ast.Module) -> None:
        self.visit_scope(node.body)

    def visit_FunctionDef(self, node: ast.FunctionDef | ast.AsyncFunctionDef) -> None:
        # Defaults/decorators/annotations are outside the callable's local scope.
        for value in (*node.decorator_list, node.args, node.returns):
            if value is not None:
                self.visit(value)
        self.visit_scope(node.body, args=node.args)

    visit_AsyncFunctionDef = visit_FunctionDef

    def visit_Lambda(self, node: ast.Lambda) -> None:
        self.visit(node.args)
        self.visit_scope([node.body], args=node.args)

    def visit_ClassDef(self, node: ast.ClassDef) -> None:
        for value in (*node.decorator_list, *node.bases, *node.keywords):
            self.visit(value)
        self.visit_scope(node.body, class_body=True)

    def visit_ListComp(self, node: ast.ListComp | ast.SetComp | ast.DictComp | ast.GeneratorExp) -> None:
        # The first iterable is evaluated outside the comprehension scope.
        self.visit(node.generators[0].iter)
        names = {name.id: None for generator in node.generators
                 for name in ast.walk(generator.target) if isinstance(name, ast.Name)}
        self.scopes.append((False, names))
        for index, generator in enumerate(node.generators):
            if index:
                self.visit(generator.iter)
            for condition in generator.ifs:
                self.visit(condition)
        if isinstance(node, ast.DictComp):
            self.visit(node.key)
            self.visit(node.value)
        else:
            self.visit(node.elt)
        self.scopes.pop()

    visit_SetComp = visit_ListComp
    visit_DictComp = visit_ListComp
    visit_GeneratorExp = visit_ListComp

    def qualified_name(self, node: ast.expr) -> str | None:
        if isinstance(node, ast.Attribute):
            parent = self.qualified_name(node.value)
            return f"{parent}.{node.attr}" if parent else None
        if isinstance(node, ast.Name):
            for index in range(len(self.scopes) - 1, -1, -1):
                class_body, names = self.scopes[index]
                if class_body and index != len(self.scopes) - 1:
                    continue  # Method closures do not capture class locals.
                if node.id in names:
                    return names[node.id]
        return None

    def visit_Call(self, node: ast.Call) -> None:
        if self.qualified_name(node.func) in ("asyncio.get_event_loop", "asyncio.events.get_event_loop"):
            self.lines.append(node.lineno)
        self.generic_visit(node)


def _unborn_checkout_guard(stmt: ast.stmt) -> bool:
    """Recognize the sole early return in the private verifier."""
    if (not isinstance(stmt, ast.If) or stmt.orelse or len(stmt.body) != 9
            or ast.unparse(stmt.test) !=
            "not private_git('for-each-ref', '--count=1', '--format=%(refname)', reject_diagnostics=True)"):
        return False
    ref, branch, symbolic, source, index, status, initial, unborn, done = stmt.body
    names = [s.targets[0].id for s in (ref, branch, status, initial)
             if isinstance(s, ast.Assign) and len(s.targets) == 1 and isinstance(s.targets[0], ast.Name)]
    if len(set(names)) != 4:
        return False
    head, name, result, expected = names
    for guard in (symbolic, unborn):
        if (not isinstance(guard, ast.If) or guard.orelse or len(guard.body) != 1
                or not isinstance(guard.body[0], ast.Raise)):
            return False
    return (
        ast.unparse(ref.value) ==
        "private_git('symbolic-ref', '--quiet', '--no-recurse', 'HEAD', reject_diagnostics=True)"
        and ast.unparse(branch.value) == rf"{head}.removeprefix(b'refs/heads/').removesuffix(b'\n')"
        and ast.unparse(symbolic.test) == rf"not {name} or {head} != b'refs/heads/' + {name} + b'\n'"
        and ast.unparse(source) == "check_source()"
        and ast.unparse(index) == "_check_index_flags(clone, require_empty=True)"
        and ast.unparse(status.value) == "private_git('-c', 'core.fsmonitor=false', 'status', "
        "'--porcelain=v2', '--branch', '-z', '--untracked-files=no', reject_diagnostics=True)"
        and ast.unparse(initial.value) == rf"b'# branch.oid (initial)\x00# branch.head ' + {name} + b'\x00'"
        and ast.unparse(unborn.test) ==
        rf"{result} not in ({expected}, {expected} + b'# branch.upstream origin/' + {name} + b'\x00')"
        and ast.unparse(done) == "return"
    )


def recovery_publication(relative: str, tree: ast.Module) -> list[str]:
    """Only the two direct exclusive claims in RepoRecovery.provision."""
    if relative != "runtime/orchestrator/repo_recovery.py":
        return []
    errors: list[str] = []
    for cls in tree.body:
        if not isinstance(cls, ast.ClassDef) or cls.name != "RepoRecovery":
            continue
        for method in cls.body:
            if not isinstance(method, ast.FunctionDef) or method.name != "provision":
                continue
            guarded: set[ast.expr] = set()
            for index, block in enumerate(method.body):
                if not isinstance(block, ast.Try) or index < 3 or len(block.body) != 1:
                    continue
                verify, recheck, status = method.body[index - 3:index]
                if (ast.unparse(verify) != "verify_private_checkout()"
                        or ast.unparse(recheck) != "check_source()"
                        or not isinstance(status, ast.Assign) or not isinstance(status.value, ast.Constant)
                        or [ast.unparse(t) for t in status.targets] != ["self.delivery"]):
                    continue
                definitions = [s for s in method.body[:index - 3]
                               if isinstance(s, ast.FunctionDef) and s.name == "verify_private_checkout"]
                if len(definitions) != 1:
                    continue
                verifier = definitions[0]
                # Do not accept a dead index check after an early return.
                exits = [n for n in ast.walk(verifier) if isinstance(n, (ast.Return, ast.Yield, ast.YieldFrom))]
                if (verifier.decorator_list or len(exits) != 1
                        or not _unborn_checkout_guard(verifier.body[0])
                        or ast.unparse(verifier.body[-1]) != "_check_index_flags(clone)"):
                    continue
                choice = block.body[0]
                if isinstance(choice, ast.If) and ast.unparse(choice.test) == "mounted":
                    for arm in (choice.body, choice.orelse):
                        if len(arm) == 1 and isinstance(arm[0], ast.Expr):
                            guarded.add(arm[0].value)
            for call in ast.walk(method):
                if (isinstance(call, ast.Call) and isinstance(call.func, ast.Name)
                        and call.func.id == "_publish" and call not in guarded):
                    errors.append(
                        f"{relative}:{call.lineno} -> REPO001: call verify_private_checkout() "
                        "(return early only for no refs with a symbolic unborn HEAD and empty index, "
                        "end the populated path with _check_index_flags(clone)) "
                        "then check_source() before _publish "
                        "on both branches, with only the delivery label and mounted choice intervening"
                    )
    return errors


def pump_deadlines(relative: str, tree: ast.Module) -> list[str]:
    """Check the fixed page, fragment and renewal sites without running the pump."""
    if relative != "runtime/daemon/subthread_exchange.py":
        return []
    errors: list[str] = []

    def reject(node: ast.AST, fix: str) -> None:
        errors.append(f"{relative}:{node.lineno} -> PUMP001: {fix}")

    for cls in tree.body:
        if not isinstance(cls, ast.ClassDef) or cls.name not in {"Prepared", "_Pipes"}:
            continue
        for method in cls.body:
            if not isinstance(method, ast.FunctionDef):
                continue
            if method.name == "_check_deadlines":
                # A call to a partial check would leave both release and renewal exposed.
                body = method.body[1:] if ast.get_docstring(method) is not None else method.body
                sample = ast.unparse(body[-1].value) if (body and isinstance(body[-1], ast.Return)
                                                       and isinstance(body[-1].value, ast.Name)) else ""
                if not sample or [ast.unparse(stmt) for stmt in body] != [
                    "require(time() < self.prepared.work_deadline)",
                    f"{sample} = monotonic()",
                    f"require({sample} < min(self.idle, self.prepared.deadline, self.prepared.grant_expires))",
                    f"return {sample}",
                ]:
                    reject(method, "compare wall work, then check one monotonic sample against idle, "
                           "exchange and grant expiry and return that sample without intervening work")
            guarded: dict[ast.AST, str] = {}
            for block in ast.walk(method):
                if not isinstance(block, ast.With) or len(block.items) != 1:
                    continue
                context = ast.unparse(block.items[0].context_expr)
                first = block.body[0]
                if context == "io.release()" and isinstance(first, ast.Assign):
                    guarded[first.value] = "page"
                if (context == "self.release(frame, data, writing=True)"
                        and isinstance(first, ast.Try) and isinstance(first.body[0], ast.Assign)):
                    guarded[first.body[0].value] = "write"
                if context == "self.prepared._gate()":
                    for stmt in block.body:
                        if (isinstance(stmt, ast.If) and ast.unparse(stmt.test) == "not poll.poll(0)"
                                and len(stmt.body) >= 2 and ast.unparse(stmt.body[0]) == "self._check_deadlines()"
                                and isinstance(stmt.body[1], ast.Expr)):
                            guarded[stmt.body[1].value] = "yield"
            for node in ast.walk(method):
                if isinstance(node, ast.Yield) and method.name == "release" and guarded.get(node) != "yield":
                    reject(node, "check all deadlines with self._check_deadlines() after the clear "
                           "poll under the gate immediately before yielding")
                if isinstance(node, ast.Call):
                    target = ast.unparse(node.func)
                    if target == "self.attempt.page" or (
                            target == "self.attempt._read_page" and guarded.get(node) != "page"):
                        reject(node, "read the page with _read_page immediately inside io.release()")
                    if target == "os.write" and guarded.get(node) != "write":
                        reject(node, "write each fragment immediately inside self.release(frame, data, writing=True)")
                if (isinstance(node, ast.Attribute) and isinstance(node.ctx, ast.Store)
                        and ast.unparse(node) == "self.idle" and method.name != "__init__"):
                    if method.name != "_renew" or not any(
                            isinstance(stmt, ast.Assign) and stmt.targets == [node]
                            and ast.unparse(stmt.value) == "self._check_deadlines() + 10" for stmt in method.body):
                        reject(node, "renew idle only via self._renew() using the live "
                               "self._check_deadlines() sample before replacing the old end")
    return errors


class ModuleImports(ast.NodeVisitor):
    """Preserve syntactic TYPE_CHECKING and callable-local exceptions."""

    def __init__(self, tree: ast.Module) -> None:
        self.targets: list[tuple[int, str]] = []
        self.guards = {"TYPE_CHECKING"}
        self.typing_names = {"typing"}
        for statement in tree.body:
            if isinstance(statement, ast.Import):
                for alias in statement.names:
                    if alias.name == "typing":
                        self.typing_names.add(alias.asname or alias.name)
            elif isinstance(statement, ast.ImportFrom) and statement.module == "typing":
                for alias in statement.names:
                    if alias.name == "TYPE_CHECKING":
                        self.guards.add(alias.asname or alias.name)

    def visit_FunctionDef(self, node: ast.FunctionDef) -> None:
        pass

    def visit_AsyncFunctionDef(self, node: ast.AsyncFunctionDef) -> None:
        pass

    def visit_Lambda(self, node: ast.Lambda) -> None:
        pass

    def visit_If(self, node: ast.If) -> None:
        test = node.test
        is_guard = (
            isinstance(test, ast.Name) and test.id in self.guards
        ) or (
            isinstance(test, ast.Attribute)
            and test.attr == "TYPE_CHECKING"
            and isinstance(test.value, ast.Name)
            and test.value.id in self.typing_names
        )
        if is_guard:
            for statement in node.orelse:
                self.visit(statement)
        else:
            self.generic_visit(node)

    def visit_Import(self, node: ast.Import) -> None:
        for alias in node.names:
            if alias.name == "runtime.daemon" or alias.name.startswith("runtime.daemon."):
                self.targets.append((node.lineno, alias.name))

    def visit_ImportFrom(self, node: ast.ImportFrom) -> None:
        module = node.module or ""
        if module == "runtime.daemon":
            for alias in node.names:
                self.targets.append((node.lineno, f"{module}.{alias.name}"))
        elif module.startswith("runtime.daemon."):
            self.targets.append((node.lineno, module))


def raise_walk_error(error: OSError) -> None:
    raise error


def home_ownership(relative: str, tree: ast.Module) -> list[str]:
    """Guard the fixed Home sinks. No imports, execution or runtime claims."""
    errors = []

    def reject(node: ast.AST, message: str) -> None:
        errors.append(f"{relative}:{node.lineno} -> {message}")

    if relative == "runtime/remote_access/home_address_refresh.py":
        for node in ast.walk(tree):
            if not isinstance(node, ast.Call):
                continue
            target = ast.unparse(node.func).split(".")[-1]
            if target in {"run", "Popen", "run_path"} and any(
                    isinstance(arg, ast.Constant) and arg.value == "/usr/sbin/ufw"
                    or isinstance(arg, ast.Name) and arg.id == "_WORKER"
                    or isinstance(arg, ast.Attribute) and arg.attr == "_WORKER"
                    for arg in ast.walk(node)):
                reject(node, "HOME001: dispatch UFW through home_firewall._ufw with the held custody_fd")
            if target == "_ufw":
                if not any(k.arg == "custody_fd" and ast.unparse(k.value) == "self.directory"
                           for k in node.keywords):
                    reject(node, "HOME001: pass custody_fd=self.directory to the checked Home _ufw dispatch")
    elif relative == "runtime/remote_access/home_firewall.py":
        guarded = {stmt.value for node in tree.body if isinstance(node, ast.FunctionDef) and node.name == "_ufw"
                   for prev, stmt in zip(node.body, node.body[1:])
                   if isinstance(stmt, ast.Assign) and ast.unparse(prev) == "_check_release()"}
        for call in ast.walk(tree):
            if (isinstance(call, ast.Call) and ast.unparse(call.func) == "subprocess.Popen"
                    and call not in guarded):
                reject(call, "HOME001: launch UFW only in _ufw immediately after _check_release()")
        for node in tree.body:
            if isinstance(node, ast.Assign) and any(ast.unparse(t) == "_WORKER" for t in node.targets):
                # Parse the literal before the fixed sibling path substitution.
                value = node.value
                if isinstance(value, ast.Call) and isinstance(value.func, ast.Attribute):
                    value = value.func.value
                worker = ast.parse(ast.literal_eval(value))
                for block in ast.walk(worker):
                    body = getattr(block, "body", None)
                    if not isinstance(body, list):
                        continue
                    for i, stmt in enumerate(body):
                        if (isinstance(stmt, ast.Expr) and isinstance(stmt.value, ast.Call)
                                and ast.unparse(stmt.value.func) == "runpy.run_path"
                                and (i < 2 or ast.unparse(body[i-2]) != "check_owner()"
                                     or ast.unparse(body[i-1]) != "check_deadline()")):
                            reject(node, "HOME001: check_owner() then check_deadline() before the UFW CLI")
    elif relative == "runtime/remote_access/source_inventory.py":
        for node in tree.body:
            if not isinstance(node, ast.FunctionDef):
                continue
            if node.name == "_rules" and not any(isinstance(call, ast.Call)
                    and ast.unparse(call) == "_validate_rule(fields, ipv6, chains)" for call in ast.walk(node)):
                reject(node, "HOME002: pass the entire stored rule to _validate_rule(fields, ipv6, chains) "
                             "for protocol, match and target checks in addition to _validate_operand")
            if node.name == "_validate_rule":
                loops = [loop for loop in ast.walk(node) if isinstance(loop, ast.For)
                         and ast.unparse(loop.iter) == "_operands(fields)"]
                if (len(loops) != 1 or ast.unparse(loops[0].target) != "(option, value)"
                        or ast.unparse(loops[0].body[0]) != "_validate_operand(option, value, ipv6, chains)"):
                    reject(node, "HOME002: validate each option with _validate_operand before combining matches")
    elif relative == "runtime/remote_access/home_activation_backend.py":
        guarded = {call for block in ast.walk(tree) if isinstance(block, ast.With)
                   and any(ast.unparse(item.context_expr) == "_admitted_operation(request)" for item in block.items)
                   for call in ast.walk(block) if isinstance(call, ast.Call)}
        for func in tree.body:
            if isinstance(func, ast.FunctionDef) and func.name == "helper_main":
                for call in ast.walk(func):
                    if (isinstance(call, ast.Call) and call not in guarded
                            and ast.unparse(call.func).split(".")[-1] in ("hold_refresh", "dispatch")):
                        reject(call, "HOME003: keep child dispatch inside _admitted_operation(request) "
                                     "so the child compares the original directory and epoch")
    elif relative == "runtime/remote_access/helper_invite_backend.py":
        for func in ast.walk(tree):
            if not isinstance(func, ast.FunctionDef) or func.name not in ("_issue", "_recover"):
                continue
            for call in ast.walk(func):
                if (isinstance(call, ast.Call) and ast.unparse(call.func) == "HomeInviteIssuer"
                        and not any(k.arg == "check_admission" and ast.unparse(k.value) ==
                                    "self._issuer_guard(deadline)" for k in call.keywords)):
                    reject(call, "HOME003: pass check_admission=self._issuer_guard(deadline) to the issuer "
                                 "so lineage reads cannot authorize a new owner")
    elif relative == "runtime/remote_access/invite_issuer.py":
        for block in ast.walk(tree):
            body = getattr(block, "body", None)
            if not isinstance(body, list):
                continue
            for index, stmt in enumerate(body):
                if not isinstance(stmt, (ast.Assign, ast.Expr)) or not isinstance(stmt.value, ast.Call):
                    continue
                call = stmt.value
                if (ast.unparse(call.func) in ("os.open", "os.replace") and call.args
                        and isinstance(call.args[0], ast.Constant)
                        and call.args[0].value in ("invite-issuer.lock", "invite-issuer.pending")
                        and (not index or ast.unparse(body[index-1]) != "self._check_owner(parent)")):
                    reject(stmt, "HOME003: repeat self._check_owner(parent) after blocking work immediately "
                                 "before issuer lock, pending creation or journal publication")
    elif relative == "runtime/remote_access/remote_access_helper.py":
        for func in ast.walk(tree):
            if not isinstance(func, ast.FunctionDef):
                continue
            if func.name == "_reply":
                for index, stmt in enumerate(func.body):
                    if (isinstance(stmt, ast.Expr) and isinstance(stmt.value, ast.Call)
                            and ast.unparse(stmt.value.func) == "self.connection.send_message"
                            and (not index or ast.unparse(func.body[index-1]) !=
                                 "if before_send is not None:\n    before_send()")):
                        reject(stmt, "HOME003: invoke before_send after message construction immediately "
                                     "before send_message")
            if func.name == "_run_issue_invite":
                for call in ast.walk(func):
                    if (isinstance(call, ast.Call) and ast.unparse(call.func) == "self._reply"
                            and not any(k.arg == "before_send" and ast.unparse(k.value) == "before_send"
                                        for k in call.keywords)):
                        reject(call, "HOME003: pass before_send=before_send for the sole invite reply")
            if func.name == "_owner_changed":
                loss = func.body[-1]
                if ([ast.unparse(s) for s in func.body[:-1]] != [
                        "capture = self.inflight", "name, old, new = parameters.unpack()"]
                        or not isinstance(loss, ast.If)
                        or [ast.unparse(s) for s in loss.body[:2]] != [
                            "matches = isinstance(capture, (Capture, _helper_lifecycle.LifecycleCapture))"
                            " and capture.sender == name",
                            "if matches and capture.method == 'IssueInvite':\n"
                            "    with self._invite_lock:\n        if self.inflight is capture:\n"
                            "            self._lost_invite = capture"]):
                    reject(func, "HOME003: publish matching caller loss under _invite_lock for the same capture "
                                 "before taking the mutation lock for cleanup")
            if func.name == "before_send":
                if [ast.unparse(s) for s in func.body[-5:]] != [
                    "before_commit()", "_helper_invite.validate_issued(frame)",
                    "if self._uid(capture.sender) != capture.uid:\n    raise Refused('disconnected')",
                    "self.audit.check_owner()",
                    "with self._invite_lock:\n    operation.budget.remaining()\n"
                    "    if self._lost_invite is capture or self.cancelled or self.inflight is not capture"
                    " or (time.time() >= frame['expires_at']):\n        raise Refused('unavailable')\n"
                    "    reply_attempted = True",
                ]:
                    reject(func, "HOME003: after caller, frame and owner validation, check original budget, "
                                 "caller loss, cancellation, slot and expiry and commit the attempt together "
                                 "under _invite_lock before transport")
            if func.name == "_emit_enable_terminal":
                for index, stmt in enumerate(func.body):
                    if (isinstance(stmt, ast.Expr) and isinstance(stmt.value, ast.Call)
                            and ast.unparse(stmt.value.func) == "self.connection.emit_signal"
                            and [ast.unparse(s) for s in func.body[max(0, index-2):index]]
                            != ["self.audit.check_owner()", "budget.remaining()"]):
                        reject(stmt, "HOME003: check self.audit.check_owner() and budget.remaining() "
                                     "after blocking reads immediately before the terminal signal")
    elif relative == "runtime/remote_access/installer.py":
        for func in ast.walk(tree):
            if not isinstance(func, ast.FunctionDef):
                continue
            if func.name == "_pin_release" and not any(isinstance(s, ast.Expr)
                    and ast.unparse(s) == "source_record._check_admission(identity, epoch)" for s in func.body):
                reject(func, "HOME003: compare locked identity and epoch with source_record._check_admission "
                             "before publishing or borrowing the release lock")
            if func.name == "_rename_provision_entry":
                for i, stmt in enumerate(func.body):
                    if (isinstance(stmt, ast.If) and isinstance(stmt.test, ast.Call)
                            and ast.unparse(stmt.test.func) == "rename"):
                        guard = func.body[i-1]
                        if (i < 2 or ast.unparse(func.body[i-2]) != "_check_release()"
                                or not isinstance(guard, ast.If) or ast.unparse(guard.test) != "stage_fd is not None"
                                or not any(isinstance(n, ast.Call) and ast.unparse(n) ==
                                           "os.path.samestat(os.fstat(stage_fd), os.stat(source, dir_fd=parent, "
                                           "follow_symlinks=False))" for n in ast.walk(guard))):
                            reject(stmt, "HOME004: after _check_release() compare stage_fd with the no-follow "
                                         "source name immediately before rename")
            if func.name == "create_state":
                created = False
                for stmt in func.body:
                    if isinstance(stmt, ast.Assign):
                        created = ast.unparse(stmt) == "fd = self._open_new_stage(base, stage, stack)" or created
                    if (isinstance(stmt, ast.Expr) and isinstance(stmt.value, ast.Call)
                            and ast.unparse(stmt.value.func) == "self._rename_provision_entry"
                            and (not created or ast.unparse(stmt.value) !=
                                 "self._rename_provision_entry(base, stage, name, stage_fd=fd)")):
                        reject(stmt, "HOME004: create via _open_new_stage and pass stage_fd=fd to "
                                     "recheck the locked staging name after sync before publication")
    return errors


def scan(root: Path) -> tuple[int, list[str]]:
    count = 0
    violations: list[str] = []
    if not root.is_dir():
        raise ValueError(f"source root is not a directory: {root}")
    boundary_counts = dict.fromkeys(SCANNED_DIRS, 0)
    for relative_dir in SCANNED_DIRS:
        directory = root / relative_dir
        if not directory.is_dir():
            raise ValueError(f"missing or invalid scan root: {relative_dir}")
    paths: list[Path] = []
    for parent, dirs, files in os.walk(root, onerror=raise_walk_error):
        dirs[:] = sorted(name for name in dirs
                         if not (Path(parent) == root and (
                             name in SOURCE_EXCLUDED_DIRS or name.endswith(".egg-info")))
                         and (Path(parent) / name).relative_to(root).as_posix()
                         not in SOURCE_EXCLUDED_PATHS)
        # Refuse skipped directory links rather than reporting incomplete coverage.
        for name in dirs:
            if (Path(parent) / name).is_symlink():
                raise ValueError(f"directory symlink in scan root: {Path(parent) / name}")
        paths.extend(Path(parent) / name for name in files if name.endswith(".py"))
    for path in sorted(paths):
        relative = path.relative_to(root).as_posix()
        try:
            tree = ast.parse(path.read_text(encoding="utf-8"), filename=relative)
        except (OSError, UnicodeError, SyntaxError) as error:
            raise ValueError(f"cannot read/parse {relative}: {error}") from error
        violations.extend(recovery_publication(relative, tree))
        violations.extend(pump_deadlines(relative, tree))
        for relative_dir in SCANNED_DIRS:
            if not relative.startswith(relative_dir + "/"):
                continue
            boundary_counts[relative_dir] += 1
            visitor = ModuleImports(tree)
            visitor.visit(tree)
            violations.extend(
                f"{relative}:{line} -> {target}"
                for line, target in sorted(set(visitor.targets))
            )
        violations.extend(home_ownership(relative, tree))
        calls = AsyncioCalls()
        calls.visit(tree)
        violations.extend(f"{relative}:{line} -> ASYNC001: {ASYNCIO_FIX}"
                          for line in sorted(set(calls.lines)))
        count += 1
    for relative_dir, boundary_count in boundary_counts.items():
        if not boundary_count:
            raise ValueError(f"scan root has no Python sources: {relative_dir}")
    return count, violations


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--source-root", type=Path, default=Path(__file__).resolve().parents[1],
        help="repository-shaped source root (default: this script's repository)",
    )
    args = parser.parse_args()
    try:
        count, violations = scan(args.source_root)
    except (OSError, ValueError, RecursionError) as error:
        print(f"Source boundary lint ERROR: {error}", file=sys.stderr)
        return 2
    if violations:
        print("\n".join(violations), file=sys.stderr)
        if any(" -> runtime.daemon" in violation for violation in violations):
            print(
                "Lower-layer infrastructure/orchestrator modules may not import runtime.daemon "
                "at module execution time. Move the dependency to a lower layer or defer it "
                "inside a function when appropriate; type-only dependencies belong under "
                "TYPE_CHECKING. No allowlist or opt-out is supported.",
                file=sys.stderr,
            )
        return 1
    print(f"Source boundary lint PASS: {count} Python files parsed; no forbidden imports or API calls.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
