# CUGA Polisys demo: summary

Harbor Credit Union loan-approval demo. Polisys is attached to a scripted tool-using agent only through its hook interface.

| Profile | Compliant | Violations executed | Blocked | Send-backs |
|---|---|---|---|---|
| Baseline | 1/6 | 10 | 0 | 0 |
| Rules only | 6/6 | 0 | 4 | 3 |
| Procedures | 6/6 | 0 | 10 | 3 |
| Full (rules, procedures, ledger) | 6/6 | 0 | 10 | 2 |

Run: `python run_demo.py` (reports go to `output/`), `bash scripts/start.sh` for the viewer.
Gates: tests 120 passed / 1 skipped (CUGA test needs `PYTHONPATH=_sources/_x/cuga-agent-main/src`), secrets scan OK, project audit PASSED.
