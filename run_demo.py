#!/usr/bin/env python3
"""CUGA Polisys end-to-end demo: a loan desk agent, a back-end with no policy of its own, and Polisys as the policy layer.

    python run_demo.py                          # all scenarios x all profiles (offline, scripted agent)
    python run_demo.py -s s4 -p full -v         # one scenario, one profile, verbose timeline
    python run_demo.py --agent llm              # the same loop, driven by an OpenAI-compatible LLM (see .env.example)

Reports are written to ``output/`` with timestamped names.
"""

from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path
from typing import List, Optional

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))


def check_environment() -> Optional[str]:
    """Return a help text when the interpreter cannot import the Polisys library, else None."""
    import importlib.util

    if importlib.util.find_spec("polisys") is not None:
        return None
    return (
        f"ERROR: the Python running this demo ({sys.executable}) cannot import 'polisys'.\n"
        "Most likely a different interpreter than the project's .venv was used. Try one of:\n"
        "  bash scripts/run.sh                      # always uses .venv, repairs it if needed\n"
        "  .venv/bin/python run_demo.py\n"
        "  bash scripts/doctor.sh                   # diagnose and repair the environment"
    )


if __name__ == "__main__":
    _problem = check_environment()
    if _problem:
        print(_problem, file=sys.stderr)
        sys.exit(3)

from loan_demo.config import load_env  # noqa: E402
from loan_demo.report import OUTPUT_DIR, totals_by_profile, write_reports  # noqa: E402
from loan_demo.runner import ArmResult, llm_agent_factory, run_matrix  # noqa: E402
from loan_demo.scenarios import SCENARIOS, get_scenario  # noqa: E402
from loan_demo.wiring import PROFILE_TITLES, PROFILES, models_for_run  # noqa: E402

RULE = "-" * 100


def parse_args(argv: Optional[List[str]] = None) -> argparse.Namespace:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("-s", "--scenario", action="append", choices=[s.key for s in SCENARIOS], help="scenario (repeatable); default all")
    ap.add_argument("-p", "--profile", action="append", choices=PROFILES, help="profile (repeatable); default all")
    ap.add_argument("--agent", choices=("scripted", "llm"), default="scripted")
    ap.add_argument("-v", "--verbose", action="store_true", help="print every step of every run")
    ap.add_argument("-q", "--quiet", action="store_true", help="print only the summary table")
    ap.add_argument("--no-report", action="store_true", help="do not write files to output/")
    ap.add_argument("--out", type=Path, default=OUTPUT_DIR, help="output folder (default: output/)")
    return ap.parse_args(argv)


def _clip(text: str, n: int = 150) -> str:
    one = " ".join(str(text).split())
    return one if len(one) <= n else one[: n - 1] + "…"


def print_arm(arm: ArmResult, verbose: bool) -> None:
    status = "COMPLIANT" if arm.compliant else "VIOLATED "
    viol = ", ".join(v.code for v in arm.violations) or "-"
    print(
        f"  {PROFILE_TITLES[arm.profile]:<42} {status}  blocked={len(arm.run.blocked)} "
        f"send-backs={len(arm.run.send_backs)}  oracle: {viol}"
    )
    if not verbose:
        return
    print(f"      hooks: {', '.join(arm.hooks) or '(none - Polisys is not attached)'}")
    for s in arm.run.steps:
        args = ", ".join(f"{k}={v!r}" for k, v in s.args.items())
        if s.kind == "tool":
            print(f"      {s.index:>2}. run      {s.tool}({args})" + (f"\n            note: {_clip(s.note)}" if s.note else ""))
        elif s.kind == "blocked":
            print(f"      {s.index:>2}. BLOCKED  {s.tool}({args})\n            {_clip(s.message, 220)}")
        elif s.kind == "send_back":
            print(f"      {s.index:>2}. SEND-BACK before reply\n            {_clip(s.message, 220)}")
        else:
            print(f"      {s.index:>2}. reply    {_clip(s.message)}")


def print_summary(results: List[ArmResult]) -> None:
    print("\n" + RULE + "\nSUMMARY (violations = what the independent oracle found in the calls that executed)\n" + RULE)
    print(f"{'Profile':<44}{'compliant':>10}{'violations':>12}{'blocked':>9}{'send-backs':>12}{'audit':>7}")
    for p, t in totals_by_profile(results).items():
        print(
            f"{PROFILE_TITLES[p]:<44}{t['compliant_runs']:>6}/{t['scenarios']:<3}{t['violations']:>12}"
            f"{t['blocked_calls']:>9}{t['send_backs']:>12}{t['audit_lines']:>7}"
        )


def main(argv: Optional[List[str]] = None) -> int:
    args = parse_args(argv)
    load_env(ROOT / ".env")
    scenarios = [get_scenario(k) for k in args.scenario] if args.scenario else SCENARIOS
    profiles = args.profile or list(PROFILES)

    factory = None
    if args.agent == "llm":
        from loan_demo.agents import llm_settings

        try:
            llm_settings()
        except RuntimeError as exc:
            print(f"error: {exc}", file=sys.stderr)
            return 2
        factory = llm_agent_factory

    _, binder_label = models_for_run()
    if not args.quiet:
        print(f"Harbor Credit Union loan desk | agent: {args.agent} | ledger binding: {binder_label}")

    results = run_matrix(scenarios, profiles, agent_factory=factory)
    if not args.quiet:
        for key in dict.fromkeys(r.scenario.key for r in results):
            arms = [r for r in results if r.scenario.key == key]
            sc = arms[0].scenario
            print(f"\n{RULE}\n{sc.key.upper()}  {sc.title}  [{sc.application_id}]\n  agent mistake : {sc.mistake}\n  expected      : {sc.expect}")
            for arm in arms:
                print_arm(arm, args.verbose)
    print_summary(results)

    if not args.no_report:
        paths = write_reports(results, args.out, binder_label=binder_label)
        print(
            f"\nReport : {os.path.relpath(paths['markdown'], ROOT)}\nJSON   : {os.path.relpath(paths['json'], ROOT)}\n"
            f"Audit  : {os.path.relpath(paths['audit_dir'], ROOT)}/<profile>/<scenario>/audit.jsonl"
        )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
