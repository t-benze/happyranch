"""Reject DB-lock/loop waits and direct synchronous SQLite in async owners.

Usage: python scripts/check_lock_loop.py [--root REPOSITORY] [--allowlist JSON]
Scope: top-level runtime/daemon/*.py and runtime/orchestrator/*.py (routes and
other subpackages excluded), plus infrastructure/database.py and db/*.py for
lock owners. Recognizes db/_db/_conn/conn/cursor/sqlite3 receivers, DB _lock,
write_lock/transaction contexts, aliases, explicit acquire/release, and
@_synchronized. Inspects one level of same-module/self helpers, not arbitrary
dynamic callbacks or a whole-program callgraph. Known DB-held publication roots
TaskQueue.enqueue/_publish_on_loop cover the admit_retry_feedback callback seam
in #2033. All waits there are checked, including bounded waits (legacy exception
must explain its safety). Future()/create_future()/run_coroutine_threadsafe
assignments and aliases identify result() waits; unrelated result methods do not.
Implicit arbitrary Database methods and dynamic receivers are outside this rule
(#2042); native execute/fetch/cursor/connect/commit/rollback and bounded_read_page are included.
"""

from __future__ import annotations

import argparse
import ast
import json
from pathlib import Path
import sys

ALLOWLIST = "scripts/lock_loop_allowlist.json"
PUBLICATION_ROOTS = {"runtime/daemon/queue.py:TaskQueue.enqueue", "runtime/daemon/queue.py:TaskQueue._publish_on_loop"}
DB_RECEIVERS = {"db", "_db", "_conn", "conn", "connection", "cursor", "cur", "sqlite3"}
SYNC_METHODS = {"execute", "executemany", "executescript", "connect", "cursor",
                "fetchone", "fetchmany", "fetchall", "commit", "rollback", "bounded_read_page"}


def local_nodes(node: ast.AST) -> list[ast.AST]:
    result = []
    for child in ast.iter_child_nodes(node):
        if isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef, ast.Lambda)):
            continue
        result.append(child)
        result.extend(local_nodes(child))
    return result


def owners(tree: ast.AST, prefix: str = "") -> dict[str, ast.AST]:
    result = {}
    for child in ast.iter_child_nodes(tree):
        if isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            name = prefix + child.name
            if not isinstance(child, ast.ClassDef):
                result[name] = child
            result.update(owners(child, name + "."))
        else:
            result.update(owners(child, prefix))
    return result


def dotted(node: ast.AST) -> str:
    return ast.unparse(node)


def check(root: Path, allowlist: dict[str, str]) -> list[str]:
    paths = sorted({*root.glob("runtime/daemon/*.py"), *root.glob("runtime/orchestrator/*.py"),
                    *root.glob("runtime/infrastructure/db/*.py"), *root.glob("runtime/infrastructure/database.py")})
    if not paths:
        raise ValueError("missing scoped source")
    findings = []
    for path in paths:
        relative = path.relative_to(root).as_posix()
        tree = ast.parse(path.read_text(encoding="utf-8"))
        funcs = owners(tree)
        infrastructure = relative.startswith("runtime/infrastructure/")
        for name, function in funcs.items():
            key = f"{relative}:{name}"
            report_name = name
            nodes = local_nodes(function)
            futures = {a.arg for a in function.args.args if a.annotation is not None
                       and any(word in dotted(a.annotation) for word in ("Future", "Task"))}
            aliases: set[str] = set()

            def db_lock(node: ast.AST) -> bool:
                text = dotted(node)
                if text in aliases:
                    return True
                if isinstance(node, ast.Call):
                    return db_lock(node.func)
                if not isinstance(node, ast.Attribute):
                    return isinstance(node, ast.Name) and node.id in {"db_lock", "write_lock"}
                parts = set(dotted(node.value).split("."))
                return (node.attr in {"_lock", "lock", "write_lock", "transaction", "transaction_immediate"}
                        and (bool(parts & {"db", "_db"}) or infrastructure and "self" in parts))

            # Fixed-point simple aliases; no guessed resolution of opaque receivers.
            for _ in range(3):
                for n in nodes:
                    if not isinstance(n, (ast.Assign, ast.AnnAssign)) or n.value is None:
                        continue
                    targets = n.targets if isinstance(n, ast.Assign) else [n.target]
                    value = n.value
                    is_future = (isinstance(value, ast.Call) and
                                 dotted(value.func).split(".")[-1] in {"Future", "create_future", "create_task", "run_coroutine_threadsafe"})
                    is_future |= isinstance(value, (ast.Name, ast.Attribute)) and dotted(value) in futures
                    for target in targets:
                        if isinstance(target, (ast.Name, ast.Attribute)):
                            if is_future or isinstance(n, ast.AnnAssign) and "Future" in dotted(n.annotation):
                                futures.add(dotted(target))
                            if db_lock(value):
                                aliases.add(dotted(target))

            def emit(node: ast.AST, rule: str, reason: str) -> None:
                findings.append((f"{relative}:{report_name}", f"{relative}:{node.lineno}: {rule} {report_name}: {reason}"))

            def inspect(node: ast.AST, held: bool, depth: int, async_owner: bool) -> None:
                nonlocal report_name
                if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef, ast.Lambda)):
                    return
                if isinstance(node, (ast.With, ast.AsyncWith)):
                    locks = [i for i in node.items if db_lock(i.context_expr)]
                    if locks and async_owner and isinstance(node, ast.With):
                        emit(node, "LOCK003", "synchronous DB lock on event loop; offload complete operation")
                    for item in node.items:
                        inspect(item.context_expr, held, depth, async_owner)
                    block(node.body, held or bool(locks), depth, async_owner)
                    return
                if isinstance(node, ast.Call):
                    target = node.func
                    if isinstance(target, ast.Attribute):
                        if target.attr == "result" and held:
                            value = target.value
                            if (isinstance(value, ast.Call) and dotted(value.func).split(".")[-1] == "run_coroutine_threadsafe"
                                    or isinstance(value, (ast.Name, ast.Attribute)) and dotted(value) in futures):
                                emit(node, "LOCK001", "loop-bound future.result() under DB ownership; remove holder-to-loop wait")
                        if (target.attr == "acquire" and db_lock(target.value) and async_owner
                                and not any(k.arg == "blocking" and isinstance(k.value, ast.Constant)
                                            and k.value.value is False for k in node.keywords)):
                            emit(node, "LOCK003", "synchronous DB acquire on event loop; offload complete operation")
                        if async_owner and target.attr in SYNC_METHODS and set(dotted(target.value).split(".")) & DB_RECEIVERS:
                            emit(node, "LOCK002", "synchronous SQLite call in async def; offload complete operation")
                    if held and depth == 0:
                        helper = None
                        if isinstance(target, ast.Name):
                            helper = (funcs.get(name + "." + target.id)
                                      or funcs.get(name.rpartition(".")[0] + "." + target.id)
                                      or funcs.get(target.id))
                        elif isinstance(target, ast.Attribute) and isinstance(target.value, ast.Name) and target.value.id == "self":
                            helper = funcs.get(name.rpartition(".")[0] + "." + target.attr)
                        if helper is not None and helper is not function:
                            saved = futures.copy()
                            for assignment in local_nodes(helper):
                                if isinstance(assignment, (ast.Assign, ast.AnnAssign)) and assignment.value is not None:
                                    value = assignment.value
                                    if isinstance(value, ast.Call) and dotted(value.func).split(".")[-1] in {"Future", "create_future", "create_task", "run_coroutine_threadsafe"}:
                                        targets = assignment.targets if isinstance(assignment, ast.Assign) else [assignment.target]
                                        futures.update(dotted(t) for t in targets)
                            parameters = helper.args.args[1:] if isinstance(target, ast.Attribute) else helper.args.args
                            for parameter, argument in zip(parameters, node.args):
                                if dotted(argument) in futures:
                                    futures.add(parameter.arg)
                            saved_name = report_name
                            report_name = next(n for n, f in funcs.items() if f is helper)
                            block(helper.body, True, 1, False)
                            report_name = saved_name
                            futures.clear()
                            futures.update(saved)
                for child in ast.iter_child_nodes(node):
                    inspect(child, held, depth, async_owner)

            def block(statements: list[ast.stmt], held: bool, depth: int, async_owner: bool) -> None:
                for statement in statements:
                    # Explicit acquires remain conservatively held until a lexical
                    # release. Try/finally and conditional control flow may overapproximate.
                    acquires = [n for n in local_nodes(statement) if isinstance(n, ast.Call)
                                and isinstance(n.func, ast.Attribute) and n.func.attr == "acquire" and db_lock(n.func.value)]
                    inspect(statement, held or bool(acquires), depth, async_owner)
                    if acquires:
                        held = True
                    if isinstance(statement, ast.Expr) and isinstance(statement.value, ast.Call):
                        call = statement.value
                        if isinstance(call.func, ast.Attribute) and call.func.attr == "release" and db_lock(call.func.value):
                            held = False

            synchronized = any(dotted(d).split(".")[-1] == "_synchronized" for d in function.decorator_list)
            block(function.body, synchronized or key in PUBLICATION_ROOTS, 0, isinstance(function, ast.AsyncFunctionDef))
    if not isinstance(allowlist, dict) or not all(
            isinstance(k, str) and ":" in k and isinstance(v, str) and v.strip() and "\n" not in v
            for k, v in allowlist.items()):
        raise ValueError("allowlist needs one-line justifications")
    return sorted({message for key, message in findings if key not in allowlist})


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=Path(__file__).resolve().parents[1])
    parser.add_argument("--allowlist", type=Path)
    args = parser.parse_args()
    try:
        allowlist = json.loads((args.allowlist or args.root / ALLOWLIST).read_text(encoding="utf-8"))
        errors = check(args.root.resolve(), allowlist)
    except (OSError, UnicodeError, SyntaxError, ValueError, TypeError) as exc:
        print(f"Lock/loop: scan incomplete ({type(exc).__name__})", file=sys.stderr)
        return 2
    print("\n".join(errors) if errors else "Lock/loop PASS")
    return int(bool(errors))


if __name__ == "__main__":
    raise SystemExit(main())
