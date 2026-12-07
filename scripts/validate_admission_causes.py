"""Synthetic admission-cause CLI contract, outside product tests and E2E.

Runs the actual checker in isolated source trees; sources must never execute.
"""

from __future__ import annotations

from pathlib import Path
import subprocess
import sys
import tempfile

CHECKER = Path(__file__).with_name("check_admission_causes.py")
SENTINEL = "raise RuntimeError('source must not execute')\n"


def write(root: Path, path: str, content: str) -> None:
    target = root / path
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(SENTINEL + content, encoding="utf-8")


def expect(root: Path, label: str, code: int, *fragments: str) -> None:
    command = [sys.executable, str(CHECKER), "--root", str(root)]
    result = subprocess.run(command, capture_output=True, text=True, timeout=30)
    output = result.stdout + result.stderr
    if result.returncode != code or any(part not in output for part in fragments):
        raise AssertionError(f"{label}: expected exit {code} and {fragments}, got {result.returncode}\n{output}")
    print(f"{label}: exit {code} (expected)")


def main() -> None:
    with tempfile.TemporaryDirectory(prefix="admission-causes-") as temp:
        root = Path(temp)
        entry = {"clearer": "runtime.daemon.probe:Owner.clear", "clear_call": "compare_clear", "max_duration": "Conditional: fresh proof; no unsafe expiry"}
        registry = {"known": entry, "measurement_unhealthy": entry}

        def data(entries: dict = registry, dynamic: dict | None = None) -> None:
            write(root, "runtime/daemon/admission_causes.py", f"ADMISSION_CAUSES = {entries!r}\nDYNAMIC_CAUSES = {dynamic or {}!r}\n")

        def producer(content: str) -> None:
            write(root, "runtime/orchestrator/probe.py", content)

        data()
        write(root, "runtime/daemon/probe.py", "class Owner:\n    def clear(self):\n        self.compare_clear()\n")
        producer("def run(accountant):\n    accountant.note_measurement_failure('new_cause')\n")
        expect(root, "unregistered literal", 1, "probe.py:3", "ADMISSION001", "new_cause")
        producer("def run(accountant):\n    accountant.note_measurement_failure('known')\n")
        expect(root, "registered literal and AST-only clear owner", 0)
        producer("accountant.note_measurement_failure(reason='new_cause')\n")
        expect(root, "module keyword producer", 1, "new_cause")
        producer("def run(accountant):\n    reason = 'known' if ready else 'new_cause'\n    accountant.note_measurement_failure(reason)\n")
        expect(root, "resolved conditional variable", 1, "new_cause")
        producer("REASON = 'known'\ndef run(accountant):\n    accountant.note_measurement_failure(REASON)\n")
        expect(root, "module constant reason", 0)
        producer("REASON = 'new_cause'\ndef run(accountant):\n    accountant.note_measurement_failure(REASON)\n")
        expect(root, "module constant missing registration", 1, "new_cause")
        producer("REASON = 'known'\ndef run(accountant, REASON):\n    accountant.note_measurement_failure(REASON)\n")
        expect(root, "parameter shadows module constant", 1, "unresolved cause")
        producer("REASON = 'known'\ndef run(accountant, reasons):\n    for REASON in reasons:\n        accountant.note_measurement_failure(REASON)\n")
        expect(root, "loop binding shadows module constant", 1, "unresolved cause")
        producer("def run(accountant, reason):\n    accountant.note_measurement_failure(reason)\n")
        expect(root, "unresolved variable", 1, "unresolved cause")
        key = "runtime/orchestrator/probe.py:run:reason"
        data(dynamic={key: "External closed enum; independently reviewed owner contract."})
        expect(root, "justified dynamic boundary", 0)
        data()
        producer("class Gate:\n    def set(self):\n        self._gate_reason = 'new_cause'\n")
        expect(root, "direct residue gate assignment", 1, "new_cause")
        producer("def evaluate():\n    return GateVerdict(False, 'new_cause')\n")
        expect(root, "another closed admission verdict", 1, "new_cause")
        producer("def evaluate():\n    return GateVerdict(admit=False, reason='known')\n")
        expect(root, "registered closed admission verdict", 0)
        producer("def run(accountant):\n    accountant.note_measurement_failure()\n")
        expect(root, "implicit measurement default registered", 0)
        data({"known": entry})
        expect(root, "implicit default cannot evade registry", 1, "measurement_unhealthy")
        data()
        write(root, "runtime/daemon/probe.py", "class Owner:\n    def unrelated(self): pass\n")
        expect(root, "clearer missing function", 1, "ADMISSION002", "no clearer")
        write(root, "runtime/daemon/probe.py", "class Owner:\n    def clear(self): pass\n")
        expect(root, "existing owner with no clear operation", 1, "no clearer")
        bind = dict(entry, generation="bind_generation")
        data({"measurement_unhealthy": bind, "known": entry})
        write(root, "runtime/daemon/probe.py", "class Owner:\n    def clear(self):\n        self.compare_clear(generation=other_generation)\n")
        expect(root, "wrong generation (#2047)", 1, "generation=bind_generation")
        write(root, "runtime/daemon/probe.py", "class Owner:\n    def clear(self):\n        self.compare_clear(generation=bind_generation)\n")
        expect(root, "exact generation clearer restored", 0)
        data({"known": entry, "measurement_unhealthy": dict(entry, max_duration="")})
        expect(root, "missing duration", 1, "max_duration")
        producer("def broken(\n")
        expect(root, "syntax failure closes scan", 2, "scan incomplete")
    print("Admission causes synthetic validation PASS")


if __name__ == "__main__":
    main()
