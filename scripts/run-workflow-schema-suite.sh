#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "${BASH_SOURCE[0]}")/.."
export WORKFLOW_SCHEMA_PYTHON=3.14
unset PYTHONOPTIMIZE
exec uv run --frozen --python "$WORKFLOW_SCHEMA_PYTHON" python scripts/run_workflow_schema_suite.py "$@"
