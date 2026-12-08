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
    dynamic_scopes = data.get("DYNAMIC_SCOPES", {})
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
            elif isinstance(node, ast.Call) and isinstance(node.func, (ast.Name, ast.Attribute)) and ast.unparse(node.func).split(".")[-1] == "AdmissionCause":
                expression = next((k.value for k in node.keywords if k.arg == "reason"),
                                  node.args[2] if len(node.args) > 2 else ast.Constant(None))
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
            cause_constructor = (isinstance(node, ast.Call) and isinstance(node.func, (ast.Name, ast.Attribute))
                                 and ast.unparse(node.func).split(".")[-1] == "AdmissionCause")
            if cause_constructor or (isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute)
                    and node.func.attr in ("note_measurement_failure", "account", "compare_update_scope")):
                enclosing = [(name, f) for name, f in owners if f.lineno <= node.lineno <= f.end_lineno]
                name, scope = max(enclosing, key=lambda item: item[1].lineno) if enclosing else ("<module>", source)
                declared = next((k.value for k in node.keywords if k.arg == "scope"),
                                node.args[3] if cause_constructor and len(node.args) > 3 else None)
                key = f"{path}:{name}:{ast.unparse(declared) if declared is not None else '<missing>'}"
                kinds = None
                if (isinstance(declared, ast.Call) and isinstance(declared.func, ast.Name)
                        and declared.func.id == "AdmissionScope"):
                    kind = next((k.value for k in declared.keywords if k.arg == "kind"),
                                declared.args[0] if declared.args else ast.Constant("host"))
                    kinds = strings(kind, scope, module=source)
                if kinds is None:
                    entry = dynamic_scopes.get(key, {})
                    if not entry.get("justification") or not entry.get("allowed_scopes"):
                        errors.append(f"{path}:{node.lineno}: ADMISSION003 explicit literal/declared-dynamic scope required: {key}")
                    else:
                        kinds = set(entry["allowed_scopes"])
                if kinds is not None:
                    if not kinds <= {"host", "org", "agent", "session"}:
                        errors.append(f"{path}:{node.lineno}: ADMISSION003 invalid scope kind; use host fallback for unknown identity")
                    reasons = strings(expression, scope, module=source) if expression is not None else None
                    if isinstance(node.func, ast.Attribute) and node.func.attr == "account":
                        reasons = {"guaranteed_cleanup_residue"}
                    for reason in reasons or ():
                        if reason in registry and not kinds <= set(registry[reason].get("allowed_scopes", [])):
                            errors.append(f"{path}:{node.lineno}: ADMISSION003 {reason} forbids scope {sorted(kinds)}; follow registered policy")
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
        policy = entry.get("scope_policy")
        scopes = entry.get("allowed_scopes")
        if (policy not in ("host", "org", "proven", "attributed") or not isinstance(scopes, (list, tuple))
                or not scopes or "host" not in scopes or not set(scopes) <= {"host", "org", "agent", "session"}
                or (policy == "host" and set(scopes) != {"host"})
                or (policy == "org" and not set(scopes) <= {"host", "org"})
                or (policy in ("proven", "attributed") and "org" in scopes)
                or entry.get("fallback_scope") != "host"
                or not all(type(entry.get(k)) is str and entry[k].strip()
                           for k in ("attribution_owner", "narrowing_proof_owner"))):
            errors.append(f"{REGISTRY}:1: ADMISSION003 {cause}: declare scope_policy/allowed_scopes/attribution_owner/narrowing_proof_owner/fallback_scope=host")
        if policy in ("proven", "attributed"):
            proof_owner = entry.get("narrowing_proof_owner", "")
            module, _, symbol = proof_owner.partition(":")
            proof_source = trees.get(module.replace(".", "/") + ".py")
            proof_function = dict(functions(proof_source)).get(symbol) if proof_source else None
            if proof_function is None or not any(isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute)
                    and n.func.attr == "compare_update_scope" and any(k.arg == "proof" for k in n.keywords)
                    for n in ast.walk(proof_function)):
                errors.append(f"{REGISTRY}:1: ADMISSION003 {cause}: narrowing owner must compare-update with explicit fresh proof")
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
    identities = data.get("CAUSE_IDENTITIES", {})
    for identity in ("legacy", "sample:legacy", "sample:<record_id>"):
        entry = identities.get(identity, {})
        module, _, symbol = entry.get("clearer", "").partition(":")
        source = trees.get(module.replace(".", "/") + ".py")
        if (entry.get("scope") != ("agent/host" if identity == "sample:<record_id>" else "host")
                or source is None or symbol not in dict(functions(source))):
            errors.append(f"{REGISTRY}:1: ADMISSION003 {identity}: declare fallback policy and existing independent clearer")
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
