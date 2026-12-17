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
CURSOR_METHODS = {"execute", "executemany", "executescript", "cursor"}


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
    views: dict[ast.AST, set[ast.withitem]] = {}
    found = set()
    aliases = set()
    attributes = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.withitem) and node.optional_vars:
            expr = node.context_expr
            if (isinstance(expr, ast.Call) and isinstance(expr.func, ast.Attribute)
                    and expr.func.attr == "coherent_read_view"):
                views.setdefault(enclosing_scope(node), set()).add(node)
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
    for scope, items in views.items():
        found.update(view_escapes(scope, items, parents))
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


def cursor_branch(node: ast.AST, name: str) -> bool:
    """Both alternatives must be direct producers or empty literals."""
    if isinstance(node, ast.IfExp):
        return cursor_branch(node.body, name) and cursor_branch(node.orelse, name)
    if isinstance(node, (ast.List, ast.Tuple, ast.Set)):
        return not node.elts
    if isinstance(node, ast.Dict):
        return not node.keys
    if isinstance(node, ast.Constant):
        return node.value in ("", b"")
    return (isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute)
            and node.func.attr in CURSOR_METHODS and isinstance(node.func.value, ast.Name)
            and node.func.value.id == name)


def consumed(node: ast.AST, parents: dict[ast.AST, ast.AST], *, closing: bool) -> bool:
    parent = parents[node]
    if isinstance(parent, ast.Attribute):
        if closing and parent.attr in {"description", "rowcount", "lastrowid"}:
            return isinstance(parent.ctx, ast.Load)
        call = parents[parent]
        return (isinstance(call, ast.Call) and call.func is parent
                and (parent.attr in {"fetchone", "fetchall", "fetchmany"} or closing and parent.attr == "close"))
    if isinstance(parent, ast.For):
        return parent.iter is node
    if isinstance(parent, ast.comprehension):
        return (parent.iter is node and not parent.is_async
                and isinstance(parents[parent], (ast.ListComp, ast.SetComp, ast.DictComp)))
    names = {"list", "tuple", "set", "sorted"}
    if not closing:
        names.update(("dict", "next"))
    return (isinstance(parent, ast.Call) and isinstance(parent.func, ast.Name)
            and parent.func.id in names and parent.args == [node] and not parent.keywords)


def view_escapes(owner: ast.AST, views: set[ast.withitem],
                 parents: dict[ast.AST, ast.AST]) -> set[ast.AST]:
    """Check lexical consumers, never infer cursor lifetimes from statement order."""
    escaped: set[ast.AST] = set()
    nodes = list(ast.walk(owner))
    closing_items: set[ast.withitem] = set()

    def loads(items: set[ast.withitem]) -> Iterator[ast.Name]:
        if not items:
            return
        names = set()
        for item in items:
            target = item.optional_vars
            if isinstance(target, ast.Name):
                names.add(target.id)
            elif target is not None:
                escaped.add(target)
        for node in nodes:
            if isinstance(node, (ast.Global, ast.Nonlocal)) and names.intersection(node.names):
                escaped.add(node)
            if not (isinstance(node, ast.Name) and isinstance(node.ctx, ast.Load) and node.id in names):
                continue
            # Resolve the innermost explicit "as" binding. A separate writer
            # or reader may independently bind the same spelling. Assignments
            # never clear the check, even if textually before the load.
            child = node
            binding = None
            deferred = False
            while child is not owner:
                parent = parents[child]
                if isinstance(parent, (*SCOPES, ast.Lambda, ast.GeneratorExp)) and parent is not owner:
                    deferred = True
                if isinstance(parent, (ast.With, ast.AsyncWith)) and binding is None:
                    # Later items in a compound with run inside earlier items.
                    active = parent.items
                    if isinstance(child, ast.withitem):
                        active = active[:active.index(child)]
                    binding = next((i for i in reversed(active) if isinstance(i.optional_vars, ast.Name)
                                    and i.optional_vars.id == node.id), None)
                child = parent
            if binding is None or (binding in items and deferred):
                escaped.add(node)
            elif binding in items:
                yield node

    for node in loads(views):
        attr = parents[node]
        if not isinstance(attr, ast.Attribute):
            # Synchronous helpers may borrow the connection itself.
            if not (isinstance(attr, (ast.keyword, ast.Compare)) or isinstance(attr, ast.Call) and node in attr.args):
                escaped.add(node)
            continue
        if attr.attr not in CURSOR_METHODS:
            continue
        value = parents[attr]
        if not isinstance(value, ast.Call) or value.func is not attr:
            escaped.add(node)
            continue
        while isinstance(branch := parents[value], ast.IfExp) and value is not branch.test:
            value = branch
        if isinstance(value, ast.IfExp) and not cursor_branch(value, node.id):
            escaped.add(node)
            continue
        if consumed(value, parents, closing=False):
            continue
        call = parents[value]
        if (isinstance(call, ast.Call) and isinstance(call.func, ast.Name) and call.func.id == "closing"
                and call.args == [value] and not call.keywords and isinstance(item := parents[call], ast.withitem)
                and isinstance(item.optional_vars, ast.Name) and isinstance(parents[item], ast.With)):
            closing_items.add(item)
        else:
            escaped.add(node)

    for node in loads(closing_items):
        if not consumed(node, parents, closing=True):
            escaped.add(node)

    # Exiting a nested with does not restore the previous local. Reject
    # overlapping bindings even when the only load looks safe in the outer block.
    protected = views | closing_items

    def check_bindings(node: ast.AST, active: dict[str, ast.withitem]) -> None:
        if node is not owner and isinstance(node, SCOPES):
            return
        if isinstance(node, (ast.With, ast.AsyncWith)):
            active = active.copy()
            for item in node.items:
                if item.optional_vars is None:
                    continue
                for target in ast.walk(item.optional_vars):
                    if not isinstance(target, ast.Name) or not isinstance(target.ctx, ast.Store):
                        continue
                    outer = active.get(target.id)
                    if outer is not None and (outer in protected or item in protected):
                        escaped.add(target)
                    active[target.id] = item
        for child in ast.iter_child_nodes(node):
            check_bindings(child, active)

    check_bindings(owner, {})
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
                                  "Use Database.execute, fetch directly or use with closing(...) inside coherent_read_view. "
                                  "Use distinct names for overlapping with bindings")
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
