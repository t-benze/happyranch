"""Check stored terminal membership for ordinary completions without importing the runtime."""

from __future__ import annotations

import argparse
import ast
from pathlib import Path
import sys

# Path B §A and orchestrator-contracts.md. Never derive the expected set from a guard.
TERMINAL = {"completed", "failed", "cancelled", "superseded"}
WRITER = "admit_task_completion_callback"


def one[T](matches: list[T], label: str) -> T:
    if len(matches) != 1:
        raise ValueError(f"expected one {label}, found {len(matches)}")
    return matches[0]


def class_body(tree: ast.Module, name: str) -> list[ast.stmt]:
    return one([n for n in tree.body if isinstance(n, ast.ClassDef) and n.name == name], name).body


def literal(node: ast.expr) -> str:
    if isinstance(node, ast.Constant) and isinstance(node.value, str):
        return node.value
    raise ValueError(f"line {node.lineno}: expected a stored status string")


def task_status_values(tree: ast.Module) -> dict[str, str]:
    members = {}
    for node in class_body(tree, "TaskStatus"):
        match node:
            case ast.Assign(targets=[ast.Name(id=key)], value=value) if key not in members:
                members[key] = literal(value)
            case _:
                raise ValueError(f"line {node.lineno}: expected unique literal TaskStatus members")
    return members


def enum_set(tree: ast.Module, name: str, members: dict[str, str]) -> tuple[int, set[str]]:
    value = one([
        n.value for n in tree.body if isinstance(n, ast.Assign)
        if any(isinstance(t, ast.Name) and t.id == name for t in n.targets)
    ], name)
    match value:
        case ast.Call(func=ast.Name(id="frozenset"), args=[ast.Set(elts=items)], keywords=[]):
            statuses = set()
            for item in items:
                if not (isinstance(item, ast.Attribute) and isinstance(item.value, ast.Name)
                        and item.value.id == "TaskStatus" and item.attr in members):
                    raise ValueError(f"line {item.lineno}: expected a known TaskStatus member")
                statuses.add(members[item.attr])
            return value.lineno, statuses
        case _:
            raise ValueError(f"line {value.lineno}: expected a frozenset of explicit TaskStatus members")


def writer_set(tree: ast.Module) -> tuple[int, set[str]]:
    method = one([n for n in class_body(tree, "Database")
                  if isinstance(n, ast.FunctionDef) and n.name == WRITER], WRITER)
    # Only a direct alternative in the transaction's refusal guard counts.
    block = one([n for n in method.body if isinstance(n, ast.Try)], "writer transaction")
    matches = []
    for guard in block.body:
        if not isinstance(guard, ast.If):
            continue
        match guard.test, guard.body:
            case ast.BoolOp(op=ast.Or(), values=terms), [*_, ast.Return(value=ast.Constant(value=False))]:
                matches.extend(status_sets(terms))
    return one(matches, 'transaction refusal for row["status"] in {...}')


def status_sets(terms: list[ast.expr]) -> list[tuple[int, set[str]]]:
    # Bind to the same row as the missing-task check, regardless of local name.
    missing = set()
    comparisons = []
    for term in terms:
        match term:
            case ast.Compare(left=ast.Name(id=row), ops=[ast.Is()], comparators=[ast.Constant(value=None)]):
                missing.add(row)
            case ast.Compare(
                left=ast.Subscript(value=ast.Name(id=row), slice=ast.Constant(value="status")),
                ops=[ast.In()], comparators=[ast.Set(elts=items)],
            ):
                comparisons.append((row, term.lineno, items))
    return [(line, {literal(item) for item in items}) for row, line, items in comparisons if row in missing]


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source-root", type=Path, default=Path(__file__).resolve().parents[1])
    root = parser.parse_args().source_root
    path, name = "runtime/models.py", "TaskStatus"
    drift = False
    try:
        members = task_status_values(ast.parse((root / path).read_bytes(), filename=path))
        for path, name in (
            ("runtime/daemon/routes/tasks.py", "_TERMINAL_TASK_STATUSES"),
            ("runtime/infrastructure/database.py", WRITER),
            ("runtime/orchestrator/run_step.py", "TERMINAL_STATES"),
        ):
            tree = ast.parse((root / path).read_bytes(), filename=path)
            line, found = writer_set(tree) if name == WRITER else enum_set(tree, name, members)
            if found != TERMINAL:
                drift = True
                print(f"{path}:{line} {name}: missing {sorted(TERMINAL - found)}, "
                      f"extra {sorted(found - TERMINAL)}. Restore the four terminal statuses, "
                      "keeping escalated nonterminal.", file=sys.stderr)
    except (OSError, SyntaxError, ValueError, RecursionError) as error:
        print(f"{path} {name}: {error}. Check the source root or review the AST pattern.",
              file=sys.stderr)
        return 2
    if drift:
        return 1
    print("Terminal membership PASS (route, writer, consumer)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
