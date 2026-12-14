"""Run the goal-end schema selectors without changing the single-process harness."""
from __future__ import annotations

import argparse
import ast
from concurrent.futures import ThreadPoolExecutor, as_completed
import hashlib
import io
import os
from pathlib import Path
import subprocess
import sys
import tarfile
import tempfile
import time

HERE = Path(__file__).resolve().parent
HARNESS = (HERE / "test-workflow-schema-load.sh").resolve()
RUNLIST = HERE / "workflow-schema-runlist.txt"
OLD_READER = "bc2a9ef3b60a972b9053115796a61fc2cdddda33"  # before #2005


def cases(node: ast.expr, tables: dict[str, tuple[str, ...]]) -> tuple[str, ...]:
    """Read literal tables, spreads and the two generator forms without executing the suite."""
    if isinstance(node, ast.Name):
        return tables[node.id]
    if isinstance(node, ast.Tuple):
        return tuple(value for item in node.elts for value in (
            cases(item.value, tables) if isinstance(item, ast.Starred) else (ast.literal_eval(item),)
        ) if value is not None)
    if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Add):
        return cases(node.left, tables) + cases(node.right, tables)
    match node:
        case ast.Call(func=ast.Name(id="tuple"), args=[ast.GeneratorExp(
            elt=ast.BinOp(left=ast.Constant(value=prefix), op=op, right=ast.Name(id=name)),
            generators=[ast.comprehension(target=ast.Name(id=target), iter=source, ifs=[])]
        )]) if target == name:
            if isinstance(op, ast.Add):
                return tuple(prefix + suffix for suffix in ast.literal_eval(source))
            if isinstance(op, ast.Mod) and isinstance(source, ast.Call) and ast.unparse(source.func) == "range":
                return tuple(prefix % n for n in range(*map(ast.literal_eval, source.args)))
    raise ValueError(f"unsupported case table: {ast.unparse(node)}")


def accepted() -> set[str]:
    source = HARNESS.read_text().split("<<'PY'\n", 1)[1].rsplit("\nPY", 1)[0]
    program = ast.parse(source)
    light = ast.parse((HERE / "workflow_startup_light_cases.py").read_text())
    tables = {"STARTUP_LIGHT_CASES": next(
        ast.literal_eval(s.value) for s in light.body if isinstance(s, ast.Assign)
        and ast.unparse(s.targets[0]) == "CASES"
    )}
    returned = next(s for s in program.body if isinstance(s, ast.FunctionDef) and s.name == "returned_tail_cases")
    for stmt in returned.body:
        if isinstance(stmt, ast.Assign) and ast.unparse(stmt.targets[0]) in ("scoped_cases", "cases"):
            tables[ast.unparse(stmt.targets[0])] = cases(stmt.value, tables)
        if isinstance(stmt, ast.Assert) and isinstance(stmt.test, ast.Compare):
            tables["returned"] = cases(stmt.test.comparators[0], tables)
            break

    selectors = set()
    for stmt in program.body:
        if isinstance(stmt, ast.Assert) and ast.literal_eval(stmt.msg) == "unknown schema-load selection":
            selectors.update(args[0] if args else "default" for args in ast.literal_eval(stmt.test.comparators[0]))
            break
        if isinstance(stmt, (ast.Assign, ast.AugAssign)):
            name = ast.unparse(stmt.target if isinstance(stmt, ast.AugAssign) else stmt.targets[0])
            if name.endswith("_CASES"):
                tables[name] = tables.get(name, ()) + cases(stmt.value, tables)
        # Also catch new literal flags, rewrites or modifiers outside the final allowlist.
        for token in ast.walk(stmt):
            if isinstance(token, ast.Constant) and isinstance(token.value, str) and token.value.startswith("--"):
                selectors.add(token.value)
        if not isinstance(stmt, ast.If):
            continue
        for call in ast.walk(stmt.test):
            if not isinstance(call, ast.Call) or not isinstance(call.func, ast.Attribute) or call.func.attr != "startswith":
                continue
            prefix = ast.literal_eval(call.args[0])
            selectors.remove(prefix)
            if prefix == "--returned-storage=":
                names = tables["returned"]
            elif prefix == "--retained-corruption-phase=":
                mapping = stmt.body[0].value.value
                names = tuple(k.arg for k in mapping.keywords)
            else:
                check = stmt.body[1].test  # assert name in (...) or if name not in VISIT_JOBS_CASES
                names = cases(check.comparators[0], tables)
            selectors.update(prefix + name for name in names)
    else:
        raise ValueError("schema-load allowlist missing")
    return selectors


def plan(notifications: bool) -> list[str]:
    classified = set()
    full = set()
    parents = set()
    classic = set()
    selected = []
    for raw in RUNLIST.read_text().splitlines():
        fields = raw.partition("#")[0].split()
        if not fields:
            continue
        match fields:
            case ["full", "--pr2-classic", flag]:
                if flag in classic:
                    raise ValueError(f"duplicate classic pair: {flag}")
                classic.add(flag)
                selected.append("--pr2-classic " + flag)
                continue
            case ["full", flag]:
                full.add(flag)
                selected.append(flag)
            case ["conditional", flag]:
                if notifications:
                    selected.append(flag)
            case ["subset", parent, flag]:
                parents.add(parent)
            case ["alias" | "on-demand", flag]:
                pass
            case _:
                raise ValueError(f"bad run list line: {raw}")
        if fields[0] in ("full", "conditional") and ("," in flag or flag in ("default", "--pr2-classic")):
            raise ValueError(f"expected one concrete selection: {raw}")
        key, sep, values = flag.partition("=")
        for value in values.split(","):
            name = key + sep + value
            if name in classified:
                raise ValueError(f"duplicate classification: {name}")
            classified.add(name)
    if classic:
        classified.add("--pr2-classic")
    expected = accepted()
    if classified != expected:
        raise ValueError(f"unclassified: {sorted(expected - classified)}, unknown: {sorted(classified - expected)}")
    if parents - full or classic - classified or not full:
        raise ValueError(f"missing full aggregate or classic target: {sorted((parents - full) | (classic - classified))}")
    return selected


def environment(selector: str, root: Path) -> dict[str, str]:
    # Never inherit a caller's export, pilot or overlay paths.
    env = {k: v for k, v in os.environ.items() if not k.startswith(("WORKFLOW_", "MIXED_DEFAULT_", "PR2_"))}
    env.update(WORKFLOW_SCHEMA_PYTHON="3.14", TMPDIR=str(root), TMP=str(root), TEMP=str(root))
    if selector == "--s6b=all":
        history = str(root / "history.db")
        env.update(WORKFLOW_HISTORY_STARTS="100", WORKFLOW_HISTORY_EXPORT=history, WORKFLOW_HISTORY_DAMAGE=history)
    if selector == "--start2=legacy_bytes":
        env["WORKFLOW_START2_GOLDEN_OUTPUT"] = str(root / "start2.golden")
    if selector == "--setup-admission=legacy_golden":
        env["WORKFLOW_SETUP_GOLDEN_OUTPUT"] = str(root / "setup.golden")
    if selector in ("--pr2-run=allowance-layout", "--pr2-run=chain-ids"):
        # Use the original reader for both comparisons, even on merged main.
        archive = subprocess.check_output(["git", "archive", OLD_READER, "runtime", "cli", "scripts"])
        with tarfile.open(fileobj=io.BytesIO(archive)) as reader:
            reader.extractall(root / "old", filter="data")
        env["PR2_OLD_READER_ROOT"] = str(root / "old")
    return env


def fingerprint(path: Path) -> str:
    with path.open("rb") as stream:
        return f"{path.stat().st_size}\t{hashlib.file_digest(stream, 'sha256').hexdigest()}"


def run(output: Path, selectors: list[str], jobs: int) -> int:
    output.mkdir(mode=0o700, parents=True)
    (output / "plan.txt").write_text("".join(f"{name}\n" for name in selectors))
    print(f"Output: {output}", flush=True)

    epoch = time.monotonic()

    def execute(number: int, selector: str) -> tuple[int, float, float]:
        start = time.monotonic()
        with (output / f"{number}.stdout").open("xb") as out, (output / f"{number}.stderr").open("xb") as err:
            with tempfile.TemporaryDirectory(prefix="schema-") as scratch:
                result = subprocess.run(["bash", str(HARNESS), *selector.split()],
                                        env=environment(selector, Path(scratch).resolve()), stdout=out, stderr=err)
        return result.returncode, start - epoch, time.monotonic() - start

    failed = False
    with ThreadPoolExecutor(max_workers=jobs) as pool, (output / "summary.tsv").open("x") as summary:
        pending = {pool.submit(execute, i, name): (i, name) for i, name in enumerate(selectors, 1)}
        header = "id\tselector\texit\tstart_s\tseconds\tstdout_bytes\tstdout_sha256\tstderr_bytes\tstderr_sha256"
        print(header, file=summary)
        print(header)
        for future in as_completed(pending):
            number, selector = pending[future]
            try:
                code, offset, seconds = future.result()
                raw = output / f"{number}.stdout"
                if code == 0:
                    with raw.open("rb") as stream:
                        if not any(line.startswith(b'SCHEMA_RUNTIME {"python": "3.14.') for line in stream):
                            failed = True
                            print(f"{selector}: missing Python 3.14 runtime record", file=sys.stderr)
                stdout = fingerprint(raw)
                stderr = fingerprint(output / f"{number}.stderr")
                row = f"{number}\t{selector}\t{code}\t{offset:.3f}\t{seconds:.3f}\t{stdout}\t{stderr}"
                failed |= code != 0
            except Exception as exc:
                print(f"{selector}: {exc}", file=sys.stderr)
                row = f"{number}\t{selector}\tMISSING\t-\t-\t-\t-\t-\t-"
                failed = True
            print(row, file=summary, flush=True)
            print(row, flush=True)
    return int(failed)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--check", action="store_true", help="check selector classification only")
    mode.add_argument("--list", action="store_true", help="print selected arguments without running")
    parser.add_argument("--notifications", action="store_true", help="include the 10,000-run notification tier")
    parser.add_argument("--only-file", type=Path, help="focused run, one selected argument line per entry")
    parser.add_argument("--output", type=Path, help="new directory for raw streams and summary.tsv")
    parser.add_argument("-j", type=int, default=6, help="maximum concurrent processes (default 6)")
    args = parser.parse_args()
    if sys.version_info[:2] != (3, 14) or not __debug__:
        parser.error("Python 3.14 with assertions enabled is required")
    if args.j < 1:
        parser.error("-j must be positive")
    try:
        selected = plan(args.notifications)
        if args.only_file:
            requested = args.only_file.read_text().splitlines()
            if not requested or len(requested) != len(set(requested)) or set(requested) - set(selected):
                parser.error(f"empty, duplicate or unavailable selections: {sorted(set(requested) - set(selected))}")
            selected = [item for item in selected if item in requested]
        if args.check:
            print(f"Classification complete, {len(selected)} entries selected")
            return 0
        if args.list:
            print(*selected, sep="\n")
            return 0
        if not args.output:
            parser.error("execution requires --output NEW_DIRECTORY")
        return run(args.output, selected, args.j)
    except (OSError, ValueError) as exc:
        parser.error(str(exc))


if __name__ == "__main__":
    sys.exit(main())
