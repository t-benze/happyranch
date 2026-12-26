"""Operator entry for a witnessed one-task audit on an offline copy."""

import argparse
import json
from pathlib import Path

from runtime.workflows.sequential_task_audit import audit_task_copy


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--database', required=True, type=Path, help='Private, quiescent, complete SQLite copy')
    parser.add_argument('--org', required=True)
    parser.add_argument('--task', required=True)
    parser.add_argument('--capture', required=True, help='Independently verified witness capture identity')
    parser.add_argument('--witness', required=True, type=Path, help='Independent admission and delivery witness')
    parser.add_argument('--session', help='Limit diagnosis to one witnessed session')
    args = parser.parse_args()
    report = audit_task_copy(args.database, org=args.org, source=args.task, capture=args.capture,
                             witness_path=args.witness, session=args.session)
    print(json.dumps(report, sort_keys=True))
    return {'clean': 0, 'integrity_failure': 1, 'incomplete': 2, 'unavailable': 3}[report['outcome']]


if __name__ == '__main__':
    raise SystemExit(main())
