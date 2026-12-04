#!/usr/bin/env bash
# Run the demo with the project's own interpreter, whatever `python` your shell resolves to.
# If .venv is missing or polisys cannot be imported, the environment is rebuilt first.
#
#   bash scripts/run.sh                    # all scenarios x all profiles
#   bash scripts/run.sh -s s4 -p full -v   # extra arguments go to run_demo.py
set -euo pipefail
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT"

if ! .venv/bin/python -c "import polisys.hooks" >/dev/null 2>&1; then
  echo "run.sh: environment not ready; running the doctor" >&2
  bash scripts/doctor.sh >&2
fi
exec .venv/bin/python run_demo.py "$@"
