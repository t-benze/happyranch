"""Check host-admission producers and declarative clearing owners without imports.

Usage: python scripts/check_admission_causes.py [--root REPOSITORY]
Scans all runtime Python note_measurement_failure calls, its default, and
_gate_reason assignments and closed GateVerdict results. Resolves literal/conditional/local and module constant reasons;
unresolved expressions need an exact justified registry allowlist entry.
Clearers must exist and contain their declared clear call (and optional generation
keyword). This is an AST ownership contract, not a control-flow/liveness proof.
"""

from __future__ import annotations

import argparse
import ast
from pathlib import Path
import sys

REGISTRY = "runtime/daemon/admission_causes.py"


def functions(tree: ast.AST, prefix: str = "") -> list[tuple[str, ast.AST]]:
    found = []
    for node in ast.iter_child_nodes(tree):
        if isinstance(node, (ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)):
            name = prefix + node.name
            if not isinstance(node, ast.ClassDef):
                found.append((name, node))
            found.extend(functions(node, name + "."))
        else:
            found.extend(functions(node, prefix))
    return found


def body_nodes(scope: ast.AST) -> list[ast.AST]:
    result = []
    for node in ast.iter_child_nodes(scope):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef, ast.Lambda)):
            continue
        result.append(node)
        result.extend(body_nodes(node))
    return result


def strings(node: ast.AST, scope: ast.AST, seen: frozenset[str] = frozenset(),
            module: ast.AST | None = None) -> set[str] | None:
    if isinstance(node, ast.Constant) and isinstance(node.value, str):
        return {node.value}
    if isinstance(node, ast.IfExp):
        left, right = strings(node.body, scope, seen, module), strings(node.orelse, scope, seen, module)
        return None if left is None or right is None else left | right
    if isinstance(node, ast.Name) and node.id not in seen:
        values = [n.value for n in body_nodes(scope)
                  if isinstance(n, (ast.Assign, ast.AnnAssign)) and n.value is not None
                  and any(isinstance(t, ast.Name) and t.id == node.id
                          for t in (n.targets if isinstance(n, ast.Assign) else [n.target]))]
        local = body_nodes(scope)
        parameters = scope.args if isinstance(scope, (ast.FunctionDef, ast.AsyncFunctionDef)) else None
        bound = {n.id for n in local if isinstance(n, ast.Name) and isinstance(n.ctx, ast.Store)}
        bound.update(n.name for n in local if isinstance(n, ast.ExceptHandler) and n.name)
        bound.update(n.asname or n.name.split(".")[0] for n in local if isinstance(n, ast.alias))
        if parameters is not None:
            bound.update(a.arg for a in (*parameters.posonlyargs, *parameters.args, *parameters.kwonlyargs))
            bound.update(a.arg for a in (parameters.vararg, parameters.kwarg) if a is not None)
        if not values and node.id not in bound and module is not None and module is not scope:
            return strings(node, module, seen, module)
        resolved = [strings(value, scope, seen | {node.id}, module) for value in values]
        if resolved and all(value is not None for value in resolved):
            return set().union(*resolved)
    return None


def check(root: Path) -> list[str]:
    tree = ast.parse((root / REGISTRY).read_text(encoding="utf-8"))
    data = {n.targets[0].id: ast.literal_eval(n.value) for n in tree.body
            if isinstance(n, ast.Assign) and isinstance(n.targets[0], ast.Name)}
    registry, dynamic = data["ADMISSION_CAUSES"], data["DYNAMIC_CAUSES"]
    if not registry or not all(isinstance(v, str) and v.strip() for v in dynamic.values()):
        raise ValueError("empty registry or unjustified dynamic cause")
    paths = sorted((root / "runtime").rglob("*.py"))
    if not paths:
        raise ValueError("missing runtime sources")
    trees = {p.relative_to(root).as_posix(): ast.parse(p.read_text(encoding="utf-8")) for p in paths}
    errors = []
    for path, source in trees.items():
        # Attribute calls at module/class scope must not evade the producer rule.
        owners = functions(source)
        for node in ast.walk(source):
            expression = None
            if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr == "note_measurement_failure":
                expression = next((k.value for k in node.keywords if k.arg == "reason"),
                                  node.args[0] if node.args else ast.Constant("measurement_unhealthy"))
            elif isinstance(node, ast.Call) and isinstance(node.func, (ast.Name, ast.Attribute)) and ast.unparse(node.func).split(".")[-1] == "GateVerdict":
                admit = next((k.value for k in node.keywords if k.arg == "admit"), node.args[0] if node.args else None)
                if isinstance(admit, ast.Constant) and admit.value is True:
                    continue
                expression = next((k.value for k in node.keywords if k.arg == "reason"),
                                  node.args[1] if len(node.args) > 1 else ast.Constant(None))
            elif isinstance(node, ast.FunctionDef) and node.name == "note_measurement_failure":
                defaults = dict(zip([a.arg for a in node.args.args][-len(node.args.defaults):], node.args.defaults))
                expression = defaults.get("reason")
            elif isinstance(node, (ast.Assign, ast.AnnAssign)):
                targets = node.targets if isinstance(node, ast.Assign) else [node.target]
                if any(isinstance(t, ast.Attribute) and t.attr == "_gate_reason" for t in targets):
                    expression = node.value
                    if isinstance(expression, ast.Constant) and expression.value is None:
                        continue
            if expression is None:
                continue
            enclosing = [(name, f) for name, f in owners if f.lineno <= node.lineno <= f.end_lineno]
            name, scope = max(enclosing, key=lambda item: item[1].lineno) if enclosing else ("<module>", source)
            causes = strings(expression, scope, module=source)
            key = f"{path}:{name}:{ast.unparse(expression)}"
            if causes is None:
                if key not in dynamic:
                    errors.append(f"{path}:{node.lineno}: ADMISSION001 unresolved cause {key}; resolve or justify in DYNAMIC_CAUSES")
            else:
                for cause in sorted(causes - registry.keys()):
                    errors.append(f"{path}:{node.lineno}: ADMISSION001 unregistered cause {cause}; declare clearer and max_duration")
    for cause, entry in registry.items():
        if not entry.get("max_duration") or isinstance(entry["max_duration"], (int, float)) and entry["max_duration"] <= 0:
            errors.append(f"{REGISTRY}:1: ADMISSION002 {cause}: missing positive/documented max_duration")
        module, symbol = entry["clearer"].split(":")
        source = trees.get(module.replace(".", "/") + ".py")
        clearer = dict(functions(source)).get(symbol) if source else None
        calls = [n for n in ast.walk(clearer) if isinstance(n, ast.Call)] if clearer else []
        matches = [n for n in calls if isinstance(n.func, ast.Attribute) and n.func.attr == entry["clear_call"]
                   and ("generation" not in entry or any(k.arg == "generation" and isinstance(k.value, ast.Name)
                        and k.value.id == entry["generation"] for k in n.keywords))]
        if clearer is None or not matches:
            errors.append(f"{REGISTRY}:1: ADMISSION002 {cause}: no clearer {entry['clearer']} containing {entry['clear_call']}"
                          + (f"(generation={entry['generation']})" if "generation" in entry else ""))
    return errors


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=Path(__file__).resolve().parents[1])
    args = parser.parse_args()
    try:
        errors = check(args.root.resolve())
    except (OSError, UnicodeError, SyntaxError, ValueError, KeyError, TypeError) as exc:
        print(f"Admission causes: scan incomplete ({type(exc).__name__})", file=sys.stderr)
        return 2
    print("\n".join(errors) if errors else "Admission causes PASS")
    return int(bool(errors))


if __name__ == "__main__":
    raise SystemExit(main())
