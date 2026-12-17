"""Source-only guard for the shared SQLite handle and Database.execute (#2190)."""
from __future__ import annotations

import argparse
import ast
from collections import Counter
from collections.abc import Iterator
from hashlib import sha256
from pathlib import Path
import sys

FACADE = "runtime/infrastructure/database.py"
# Only these connection owners may freely use self._conn. Even in these
# modules, extracting a handle from another Database requires review.
OWNERS = {
    FACADE, "runtime/infrastructure/schedule_store.py", "runtime/infrastructure/work_hours_store.py",
    "runtime/knowledge/archives.py", "runtime/daemon/direct_connect_store.py", "runtime/daemon/metrics_store.py",
    *(f"runtime/infrastructure/db/{name}.py" for name in (
        "attachments", "audit", "authority_policy", "authority_v1", "authority_v2_attempts",
        "authority_v2_continuation", "dreams", "jobs", "knowledge", "reply_delivery", "reply_exchange",
        "schema", "sessions", "shared_artifacts", "task_attributes", "tasks", "thread_guests",
        "threads", "workspace_cleanup",
    )),
}
SCOPES = (ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)


def raw(node: ast.AST) -> bool:
    if isinstance(node, ast.Attribute):
        return node.attr == "_conn" or (
            node.attr in {"conn", "connection", "_connection", "cursor"}
            and ast.unparse(node.value).split(".")[-1] in {"db", "_db", "database", "_database"})
    if isinstance(node, ast.Call):
        name = getattr(node.func, "id", None) or getattr(node.func, "attr", None)
        return name == "_conn" or (name in {"getattr", "__getattribute__"}
            and any(isinstance(arg, ast.Constant) and arg.value == "_conn" for arg in node.args))
    return isinstance(node, ast.Subscript) and isinstance(node.slice, ast.Constant) and node.slice.value == "_conn"


def sites(path: str, tree: ast.Module, lines: list[str]) -> list[tuple[int, str, str]]:
    """Pin reviewed uses to their owner, enclosing with scopes and source, independent of line numbers."""
    parents = {child: node for node in ast.walk(tree) for child in ast.iter_child_nodes(node)}

    def ancestors(node: ast.AST) -> list[ast.AST]:
        chain = []
        while node in parents:
            node = parents[node]
            chain.append(node)
        return chain[::-1]

    def enclosing_scope(node: ast.AST) -> ast.AST:
        return next((p for p in reversed(ancestors(node)) if isinstance(p, SCOPES)), tree)

    # A from-import can rename service._conn. Qualified calls already expose
    # the original attribute to raw(), even when the module itself is aliased.
    helpers = {(name.asname, enclosing_scope(n))
               for n in ast.walk(tree) if isinstance(n, ast.ImportFrom)
               for name in n.names if name.name == "_conn" and name.asname}
    found = set()
    aliases = set()
    attributes = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.withitem) and node.optional_vars:
            expr, target = node.context_expr, node.optional_vars
            if (isinstance(expr, ast.Call) and isinstance(expr.func, ast.Attribute)
                    and expr.func.attr == "coherent_read_view"):
                if isinstance(target, ast.Name):
                    found.update(view_escapes(enclosing_scope(node), parents[node], target, parents))
                else:
                    found.add(target)
        if not raw(node) and not (helpers and isinstance(node, ast.Call) and isinstance(node.func, ast.Name)
                                  and any((node.func.id, p) in helpers for p in ancestors(node))):
            continue
        owner = ".".join(n.name for n in ancestors(node) if isinstance(n, SCOPES))
        if (path in OWNERS and isinstance(node, ast.Attribute) and ast.unparse(node) == "self._conn"
                and owner != "TasksMixin.record_coding_heartbeat_uncommitted"):
            continue
        found.add(node)
        parent = parents[node]
        if isinstance(parent, (ast.Assign, ast.AnnAssign)):
            for target in parent.targets if isinstance(parent, ast.Assign) else [parent.target]:
                if isinstance(target, ast.Name):
                    aliases.add((owner, target.id))
                elif isinstance(target, ast.Attribute):
                    attributes.add((owner.rpartition(".")[0], ast.unparse(target)))
    # A saved handle can also be used after leaving the block that acquired it.
    result = []
    for node in ast.walk(tree):
        if node not in found and not (
            (aliases and isinstance(node, ast.Name) or attributes and isinstance(node, ast.Attribute))
            and isinstance(node.ctx, ast.Load)
        ):
            continue
        chain = ancestors(node)
        owner = ".".join(n.name for n in chain if isinstance(n, SCOPES))
        if node not in found:
            if isinstance(node, ast.Name):
                if (owner, node.id) not in aliases:
                    continue
            elif (owner.rpartition(".")[0], ast.unparse(node)) not in attributes:
                continue
        scopes = [lines[n.lineno - 1].strip() for n in chain if isinstance(n, (ast.With, ast.AsyncWith))]
        line = lines[node.lineno - 1].strip()
        signature = sha256("\n".join([*scopes, line]).encode()).hexdigest()[:16]
        result.append((node.lineno, f"{path}:{owner}", signature))
    return result


def view_escapes(owner: ast.AST, view: ast.With | ast.AsyncWith, target: ast.Name,
                 parents: dict[ast.AST, ast.AST]) -> set[ast.AST]:
    """Track direct local bindings within this function, including cursor aliases."""
    borrowed = {target.id}
    escaped = set()

    def local_nodes(node: ast.AST) -> Iterator[ast.AST]:
        for child in ast.iter_child_nodes(node):
            if not isinstance(child, SCOPES):
                yield from local_nodes(child)
                yield child

    def live(value: ast.AST | None) -> bool:
        if isinstance(value, ast.Call) and isinstance(value.func, ast.Attribute):
            return value.func.attr in {"cursor", "execute", "executemany", "executescript"} and live(value.func.value)
        return isinstance(value, ast.Name) and value.id in borrowed

    # Postorder processes assignments after their RHS, including rows = rows.fetchall().
    nodes = list(local_nodes(owner))
    outer = {name for n in nodes if isinstance(n, (ast.Global, ast.Nonlocal)) for name in n.names}
    if target.id in outer:
        escaped.add(target)
    inside = set(ast.walk(view))
    for node in nodes[nodes.index(parents[target]) + 1:]:
        if isinstance(node, ast.Name) and isinstance(node.ctx, ast.Load) and live(node) and node not in inside:
            escaped.add(node)
        elif isinstance(node, (ast.Assign, ast.AnnAssign, ast.NamedExpr)) and node.value:
            targets = node.targets if isinstance(node, ast.Assign) else [node.target]
            for dest in targets:
                if node in inside and live(node.value):
                    if isinstance(dest, ast.Name) and dest.id not in outer:
                        borrowed.add(dest.id)
                    else:
                        escaped.add(node)
                elif isinstance(dest, ast.Name) and parents[node] in (owner, view, parents[view]):
                    borrowed.discard(dest.id)
        elif isinstance(node, ast.withitem) and isinstance(node.optional_vars, ast.Name):
            borrowed.discard(node.optional_vars.id)
        elif node in inside and isinstance(node, (ast.Return, ast.Yield, ast.YieldFrom)) and live(node.value):
            escaped.add(node)
        elif node in inside and isinstance(node, ast.Call):
            # Existing synchronous helpers borrow the connection in scope.
            if isinstance(node.func, ast.Name) and node.func.id in {"list", "tuple", "set", "dict", "sorted", "next"}:
                continue
            for arg in [*node.args, *(kw.value for kw in node.keywords)]:
                if live(arg) and not (isinstance(arg, ast.Name) and arg.id == target.id):
                    escaped.add(arg)
    return escaped


def materializes(tree: ast.Module) -> bool:
    # Positive contract: a sole synchronous, locked implementation, with
    # unconditional close and a detached result. A renamed cursor, indirect
    # return, generator or extra early return must not silently evade the rule.
    methods = [item for cls in tree.body if isinstance(cls, ast.ClassDef) and cls.name == "Database"
               for item in cls.body if isinstance(item, (ast.FunctionDef, ast.AsyncFunctionDef))
               and item.name == "execute"]
    if len(methods) != 1 or not isinstance(methods[0], ast.FunctionDef):
        return False
    method = methods[0]
    body = method.body[1:] if ast.get_docstring(method) is not None else method.body
    if ([ast.unparse(d) for d in method.decorator_list] != ["_synchronized"]
            or len(body) != 1 or not isinstance(body[0], ast.With) or len(body[0].items) != 1):
        return False
    item = body[0].items[0]
    if not isinstance(item.optional_vars, ast.Name) or ast.unparse(item.context_expr) != "closing(self._conn.cursor())":
        return False
    cur = item.optional_vars.id
    return [ast.unparse(stmt) for stmt in body[0].body] == [
        f"{cur}.execute(sql, parameters)",
        f"return _ExecuteResult(iter({cur}.fetchall()), {cur}.rowcount, {cur}.lastrowid, {cur}.description)",
    ]


def inventory(path: Path) -> Counter[tuple[str, str]]:
    counts = Counter()
    for line in path.read_text(encoding="utf-8").splitlines():
        if fields := line.partition("#")[0].split():
            owner, *signatures = fields
            counts.update((owner, sig) for sig in signatures)
    return counts


def check(root: Path) -> list[str]:
    scripts = root / "scripts"
    allowed = inventory(scripts / "shared_connection_allowlist.txt")
    baseline = inventory(scripts / "shared_connection_baseline.txt")
    pinned = inventory(scripts / "shared_connection_baseline.pin")
    errors = [f"{owner}: DB003 remove {count} unapproved baseline reference(s) {sig}"
              for (owner, sig), count in (baseline - pinned).items()]
    for package in ("runtime", "cli"):
        paths = sorted((root / package).rglob("*.py"))
        if not paths:
            raise ValueError(f"missing {package}")
        for source in paths:
            path = source.relative_to(root).as_posix()
            code = source.read_text(encoding="utf-8")
            if path != FACADE and not any(word in code for word in ("conn", "cursor", "coherent_read_view")):
                continue
            tree = ast.parse(code, filename=path)
            if path == FACADE and not materializes(tree):
                errors.append(f"{path}: DB002 keep Database.execute synchronized, fetch all rows and "
                              "close the cursor in scope before returning _ExecuteResult")
            for lineno, owner, sig in sites(path, tree, code.splitlines()):
                if allowed[owner, sig]:
                    allowed[owner, sig] -= 1
                elif baseline[owner, sig]:
                    baseline[owner, sig] -= 1
                else:
                    errors.append(f"{path}:{lineno}: DB001 raw connection in {owner} ({sig}). "
                                  "Use Database.execute or consume rows inside coherent_read_view")
    if not (root / FACADE).is_file():
        raise ValueError("missing Database facade")
    for owner, sig in allowed + baseline:
        errors.append(f"{owner}: remove stale shared connection exception {sig}")
    return errors


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=Path(__file__).resolve().parents[1])
    try:
        errors = check(parser.parse_args().root)
    except (OSError, SyntaxError, ValueError) as exc:
        print(f"Shared connection scan incomplete ({exc})", file=sys.stderr)
        return 2
    print("\n".join(errors) if errors else "Shared connection PASS")
    return int(bool(errors))


if __name__ == "__main__":
    raise SystemExit(main())
