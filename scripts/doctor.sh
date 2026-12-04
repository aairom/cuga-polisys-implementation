#!/usr/bin/env bash
# Diagnose (and by default repair) the local environment, then smoke-test the demo.
#
#   bash scripts/doctor.sh              # check, fix what can be fixed, smoke-test
#   bash scripts/doctor.sh --no-fix     # check only; exit 1 on the first problem class found
#   bash scripts/doctor.sh --tests      # also run the unit tests
#
# Environment overrides (used by the tests):
#   DOCTOR_PROJECT_DIR  project folder to check (default: the folder above scripts/)
#   DOCTOR_SETUP        command that creates/refreshes .venv (default: the python-env skill script)
# Exit codes: 0 healthy (possibly after a repair), 1 a problem remains.
set -uo pipefail

ROOT="${DOCTOR_PROJECT_DIR:-$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)}"
cd "$ROOT" || exit 1
SETUP="${DOCTOR_SETUP:-bash .bob/skills/python-env/scripts/setup_env.sh --force .}"

FIX=1; TESTS=0
for arg in "$@"; do
  case "$arg" in
    --no-fix) FIX=0 ;;
    --tests) TESTS=1 ;;
    -h|--help) sed -n 2,12p "$0"; exit 0 ;;
    *) echo "unknown option: $arg" >&2; exit 2 ;;
  esac
done

FAILED=0
pass()  { printf 'PASS   %s\n' "$1"; }
fixed() { printf 'FIXED  %s\n' "$1"; }
warn()  { printf 'WARN   %s\n' "$1"; }
fail()  { printf 'FAIL   %s\n' "$1"; FAILED=1; }
hint()  { printf '       -> %s\n' "$1"; }

VENV_PY=".venv/bin/python"
PIN="$(grep -Eo '@[0-9a-f]{40}' requirements.txt 2>/dev/null | head -1 | tr -d '@')"

# --- checks ------------------------------------------------------------------------------------------------------------
venv_works()      { [ -x "$VENV_PY" ] && "$VENV_PY" -c "import sys" >/dev/null 2>&1; }
imports_ok()      { "$VENV_PY" -c "import polisys.hooks, polisys.package, pytest, streamlit" >/dev/null 2>&1; }
installed_commit() {
  # the git commit the installed polisys was built from (direct_url.json written by uv/pip)
  "$VENV_PY" - <<'PY' 2>/dev/null
import glob, json, site
for sp in site.getsitepackages():
    for f in glob.glob(sp + "/polisys-*.dist-info/direct_url.json"):
        print(json.load(open(f)).get("vcs_info", {}).get("commit_id", ""))
        raise SystemExit
PY
}

repair() {
  [ "$FIX" -eq 1 ] || return 1
  hint "repairing: $SETUP"
  eval "$SETUP" >/dev/null 2>&1 && return 0
  hint "repair command failed (offline? uv missing?); run it by hand to see the error"
  return 1
}

# 1. virtual environment present and its interpreter runs
if venv_works; then
  pass "virtual environment: $VENV_PY runs ($("$VENV_PY" --version 2>&1))"
else
  fail "virtual environment missing or its interpreter is broken (moved folder, removed uv Python, ...)"
  if repair && venv_works; then fixed "virtual environment rebuilt"; FAILED=0
  else hint "fix: bash .bob/skills/python-env/scripts/setup_env.sh --force ."; fi
fi

# 2. dependencies import (this is the exact failure behind 'No module named polisys')
if venv_works; then
  if imports_ok; then
    pass "imports: polisys, pytest, streamlit"
  else
    fail "an import fails in .venv: $("$VENV_PY" -c 'import polisys.hooks, polisys.package, pytest, streamlit' 2>&1 | tail -1)"
    if repair && imports_ok; then fixed "dependencies reinstalled"; FAILED=0
    else hint "fix: bash .bob/skills/python-env/scripts/setup_env.sh --force ."; fi
  fi
fi

# 3. polisys is the pinned commit
if venv_works && imports_ok && [ -n "$PIN" ]; then
  GOT="$(installed_commit)"
  if [ "$GOT" = "$PIN" ]; then pass "polisys pinned commit ${PIN:0:8} is installed"
  elif [ -z "$GOT" ]; then warn "cannot read the installed polisys commit (editable install?); pin is ${PIN:0:8}"
  else
    fail "polisys commit is ${GOT:0:8}, requirements.txt pins ${PIN:0:8}"
    if repair; then fixed "polisys re-synced to the pinned commit"; FAILED=0; fi
  fi
fi

# 4. the shell that started this script is not inside a different virtual environment
if [ -n "${VIRTUAL_ENV:-}" ] && [ "$VIRTUAL_ENV" != "$ROOT/.venv" ]; then
  warn "another virtual environment is active ($VIRTUAL_ENV); 'python run_demo.py' would use it, not this project's"
  hint "run: deactivate; source .venv/bin/activate     or     bash scripts/run.sh"
else
  pass "no conflicting virtual environment is active"
fi

# 5. policy package validates against the tool schemas
if venv_works && imports_ok && [ -x .venv/bin/polisys ]; then
  OUT="$(.venv/bin/polisys validate policy/package.json --tools policy/tools.json 2>&1 | tail -1)"
  if printf '%s' "$OUT" | grep -q "0 errors, 0 warnings"; then pass "policy package validates ($OUT)"
  else fail "policy package: $OUT"; hint "rebuild from policy/draft.json (see Docs/Policy-Authoring.md)"; fi
fi

# 6. smoke test: the demo end to end, offline, no files written
if venv_works && imports_ok && [ -f run_demo.py ]; then
  SMOKE="$("$VENV_PY" run_demo.py -q --no-report 2>&1)"; RC=$?
  if [ "$RC" -eq 0 ] && printf '%s' "$SMOKE" | grep -q "6/6"; then
    pass "demo smoke test: run_demo.py exit 0, Polisys profiles compliant 6/6"
  else
    fail "demo smoke test failed (exit $RC); last lines:"; printf '%s\n' "$SMOKE" | tail -8 | sed 's/^/       | /'
  fi
fi

# 7. optional unit tests
if [ "$TESTS" -eq 1 ] && venv_works && imports_ok; then
  if bash .bob/skills/test-gate/scripts/run_tests.sh . >/tmp/doctor_tests.$$ 2>&1; then
    pass "unit tests: $(grep -E 'passed' /tmp/doctor_tests.$$ | tail -1)"
  else
    fail "unit tests failed"; tail -15 /tmp/doctor_tests.$$ | sed 's/^/       | /'
  fi
  rm -f /tmp/doctor_tests.$$
fi

echo
if [ "$FAILED" -eq 0 ]; then echo "doctor: healthy. Run the demo with: bash scripts/run.sh"; exit 0; fi
echo "doctor: problems remain (see FAIL lines above)."; exit 1
