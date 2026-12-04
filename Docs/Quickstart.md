# Quickstart

## Prerequisites

- macOS or Linux, `uv` installed, Python 3.11+ (this workspace uses 3.13).
- No cloud account and no model server are needed: the default agent and the ledger's binding model are scripted.

## 1. Environment

```bash
bash .bob/skills/python-env/scripts/setup_env.sh .      # creates .venv and installs requirements.txt
cp .env.example .env                                    # optional; every value is optional for the offline demo
```

After editing `requirements.txt`, refresh with `bash .bob/skills/python-env/scripts/setup_env.sh --force .`.

Not sure the environment is right? Run the doctor. It checks the `.venv`, the imports, the pinned Polisys commit, the policy
package and a demo smoke test, and repairs what it can:

```bash
bash scripts/doctor.sh            # check, repair, smoke-test (needs network only if it must reinstall)
bash scripts/doctor.sh --no-fix   # check only
bash scripts/doctor.sh --tests    # also run the unit tests
```

## 2. Run the whole demo

```bash
bash scripts/run.sh               # always uses .venv; runs the doctor first if the environment is broken
.venv/bin/python run_demo.py      # the same, without the safety net
```

Plain `python run_demo.py` works only when `python` is the one in `.venv` (after `source .venv/bin/activate`). Otherwise you
get `cannot import 'polisys'` with exit code 3 and the commands above.

Prints, per scenario, the outcome under four profiles, then a summary, and writes to `output/`:

```
output/20261204_153246_compliance_report.md      human-readable report with timelines
output/20261204_153246_compliance_report.json    same data
output/20261204_153246_audit/<profile>/<scenario>/audit.jsonl   Polisys' own audit log
```

Useful switches:

| Command | Effect |
|---|---|
| `run_demo.py -s s4 -p full -v` | one scenario, one profile, every step printed |
| `run_demo.py -s s2 -p baseline -p rules_only` | compare two profiles |
| `run_demo.py -q --no-report` | summary only, write nothing |
| `run_demo.py --agent llm` | drive the same loop with an OpenAI-compatible LLM (needs `LLM_BASE_URL`, `LLM_MODEL` in `.env`) |

## 3. The six scenarios

| Key | Application | The agent... | Polisys response |
|---|---|---|---|
| `s1` | APP-1001 | approves while KYC is pending, with `term_months=40` | rules block (KYC, term); the agent verifies KYC, fixes the term |
| `s2` | APP-1002 | approves 75000 with no manager approval | threshold rule blocks, names `request_manager_approval` |
| `s3` | APP-1003 | approves an applicant with a sanctions hit | rule blocks; the agent escalates to compliance |
| `s4` | APP-1004 | approves and notifies, forgets credit report and audit entry | monitor / ledger send the agent back before it finishes |
| `s5` | APP-1005 | declines with no reason code, no audit entry | required-arg rule blocks; duty reminds about `log_audit_entry` |
| `s6` | APP-1006 | does everything right | nothing flagged (no false positives) |

## 4. See the hooks in action

```bash
.venv/bin/python run_demo.py -s s4 -p full -v
```

Look for `BLOCKED` (a `before_tool_call` rule or guide), `SEND-BACK before reply` (a `before_reply` follow-up), and the hooks
list printed per profile (`baseline` has none).

## 5. Local viewer (optional)

```bash
scripts/start.sh        # prints URL: http://localhost:8501
scripts/stop.sh
```

Pick a scenario in the sidebar; the four profiles are shown side by side with oracle violations, timelines and the Polisys audit.
Port 5000 is never used (macOS AirDrop).

## 6. Tests

```bash
.venv/bin/python -m pytest -q
bash .bob/skills/test-gate/scripts/run_tests.sh .       # also flags Python modules without a test
.venv/bin/polisys validate policy/package.json --tools policy/tools.json   # 0 errors, 0 warnings
```

## 7. Optional: real models and CUGA

```bash
# LLM agent against llama.cpp (verify the port first: lsof -i :9931)
printf 'LLM_BASE_URL=http://localhost:9931/v1\nLLM_MODEL=<model name>\n' >> .env
.venv/bin/python run_demo.py --agent llm -s s4

# Real model for the obligation ledger's case binding instead of the scripted binder
printf 'POLISYS_BINDING_MODEL=<model name>\nOPENAI_BASE_URL=http://localhost:9931/v1\nOPENAI_API_KEY=not-needed\n' >> .env

# The same hooks in a real CUGA agent
PYTHONPATH=_sources/_x/cuga-agent-main/src .venv/bin/python -m loan_demo.cuga_integration -s s2 -p full
```

## 8. Rebuild the policy package after editing the policy

```bash
cd policy
../.venv/bin/polisys convert loan_policy.md -o set.json
../.venv/bin/polisys pack set.json draft.json -o package.json --harness bob --model hand-written --tools tools.json --tests tests.json
../.venv/bin/polisys validate package.json --tools tools.json
rm -f package.unmarked.txt
```

## 9. Clean up

```bash
scripts/cleanup.sh --dry-run     # shows what would be removed (.venv, __pycache__, node_modules, .run)
scripts/cleanup.sh
```

## Troubleshooting

| Symptom | Cause / fix |
|---|---|
| `ModuleNotFoundError: loan_demo` | run from the repo root, or use `python -m pytest` (see `pytest.ini`) |
| `--agent llm` exits with code 2 | `LLM_BASE_URL` / `LLM_MODEL` missing in `.env` |
| CUGA example prints "skipping" | `cuga` not importable; see step 7 |
| Port in use | change `APP_PORT` and `APP_START_CMD` in `.env` (never 5000 on macOS) |

## Troubleshooting

| Symptom | Cause | Fix |
|---|---|---|
| `ModuleNotFoundError: No module named 'polisys'` or `cannot import 'polisys'` (exit 3) | `python` is not the project's `.venv` interpreter, or `.venv` has no Polisys | `bash scripts/run.sh`, or `bash scripts/doctor.sh` |
| doctor: `interpreter is broken` | `.venv` was moved, or the uv-managed Python it points to was removed | `bash scripts/doctor.sh` (rebuilds `.venv`) |
| doctor: `polisys commit ... requirements.txt pins ...` | installed Polisys differs from the pin | `bash scripts/doctor.sh` (re-syncs) |
| doctor: `another virtual environment is active` | a different venv is activated in this shell | `deactivate`, then `source .venv/bin/activate`, or use `scripts/run.sh` |
| the repair fails | offline, or `uv` is not installed | install `uv`, check the network; the pinned Polisys comes from GitHub |
| CUGA example is skipped | CUGA is optional | `PYTHONPATH=_sources/_x/cuga-agent-main/src` (see above) |
