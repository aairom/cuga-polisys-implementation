"""Compliance report: what the agent did, what Polisys did about it, and what the independent oracle says actually happened.

Outputs (written to ``output/`` with timestamped names, see skill ``io-folders``):

    YYYYmmdd_HHMMSS_compliance_report.md    human-readable, with a per-scenario timeline
    YYYYmmdd_HHMMSS_compliance_report.json  the same data for tools
    YYYYmmdd_HHMMSS_audit/<profile>/<scenario>/audit.jsonl   Polisys' own audit log, one line per decision
"""

from __future__ import annotations

import json
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List, Optional

from loan_demo.oracle import CATALOG
from loan_demo.runner import ArmResult
from loan_demo.wiring import PROFILE_TITLES, PROFILES

ROOT = Path(__file__).resolve().parent.parent
OUTPUT_DIR = ROOT / "output"


def timestamp() -> str:
    return datetime.now().strftime("%Y%m%d_%H%M%S")


def timestamped(name: str, ts: Optional[str] = None) -> str:
    """``YYYYmmdd_HHMMSS_<name>`` - the naming rule for everything written to ``output/``."""
    return f"{ts or timestamp()}_{name}"


# -- aggregation --------------------------------------------------------------------------------------------------------
def totals_by_profile(results: List[ArmResult]) -> Dict[str, Dict[str, int]]:
    out: Dict[str, Dict[str, int]] = {}
    for p in PROFILES:
        arms = [r for r in results if r.profile == p]
        if not arms:
            continue
        out[p] = {
            "scenarios": len(arms),
            "compliant_runs": sum(r.compliant for r in arms),
            "violations": sum(len(r.violations) for r in arms),
            "blocked_calls": sum(len(r.run.blocked) for r in arms),
            "send_backs": sum(len(r.run.send_backs) for r in arms),
            "audit_lines": sum(len(r.audit) for r in arms),
        }
    return out


def violations_by_code(results: List[ArmResult], profile: str) -> Dict[str, int]:
    out: Dict[str, int] = {}
    for r in (r for r in results if r.profile == profile):
        for v in r.violations:
            out[v.code] = out.get(v.code, 0) + 1
    return out


def polisys_interventions(arm: ArmResult) -> List[Dict[str, str]]:
    """The audit lines that changed the run: a denied call, a reminder, an open item, a follow-up."""
    keep = {"deny", "block", "remind", "open", "followup", "order_warning"}
    return [
        {
            "hook": line["hook"],
            "tool": line["tool"],
            "rule_id": line["rule_id"],
            "component": line["component"],
            "verdict": line["verdict"],
            "evidence": line["evidence"],
        }
        for line in arm.audit
        if line["verdict"] in keep
    ]


# -- markdown -----------------------------------------------------------------------------------------------------------
def _short(text: str, n: int = 140) -> str:
    line = " ".join(str(text).split())
    return line if len(line) <= n else line[: n - 1] + "…"


def _args(args: Dict[str, Any]) -> str:
    return ", ".join(f"{k}={v!r}" for k, v in args.items())


def render_markdown(results: List[ArmResult], *, binder_label: str = "scripted binder (offline)") -> str:
    totals = totals_by_profile(results)
    lines: List[str] = ["# Harbor Credit Union - Polisys compliance report", ""]
    lines += [
        f"Generated {datetime.now().isoformat(timespec='seconds')}. Binding model for the obligation ledger: {binder_label}.",
        "",
        "The same sloppy agent plans were run under four profiles. A violation is something the independent oracle found in "
        "the calls that **actually executed** against the back-end (blocked calls never reach it).",
        "",
        "## Summary by profile",
        "",
        "| Profile | Compliant runs | Violations that executed | Calls blocked | Send-backs | Audit lines |",
        "|---|---|---|---|---|---|",
    ]
    for p, t in totals.items():
        lines.append(
            f"| {PROFILE_TITLES[p]} | {t['compliant_runs']}/{t['scenarios']} | {t['violations']} | "
            f"{t['blocked_calls']} | {t['send_backs']} | {t['audit_lines']} |"
        )

    lines += ["", "## Violations by policy section", "", "| Violation | Policy § | " + " | ".join(PROFILE_TITLES[p] for p in totals) + " |"]
    lines.append("|---|---|" + "---|" * len(totals))
    for code, (section, desc) in CATALOG.items():
        counts = [violations_by_code(results, p).get(code, 0) for p in totals]
        if any(counts):
            lines.append(f"| {desc} | {section} | " + " | ".join(str(c) for c in counts) + " |")

    lines += ["", "## Scenario timelines", ""]
    for key in dict.fromkeys(r.scenario.key for r in results):
        arms = [r for r in results if r.scenario.key == key]
        sc = arms[0].scenario
        lines += [
            f"### {sc.key.upper()} - {sc.title} ({sc.application_id})",
            "",
            f"- Agent mistake: {sc.mistake}",
            f"- Expected policy response: {sc.expect}",
            "",
            "| Profile | Outcome | Blocked | Send-backs | Oracle violations |",
            "|---|---|---|---|---|",
        ]
        for a in arms:
            viol = ", ".join(v.code for v in a.violations) or "none"
            lines.append(
                f"| {PROFILE_TITLES[a.profile]} | {'compliant' if a.compliant else 'VIOLATED'} | "
                f"{len(a.run.blocked)} | {len(a.run.send_backs)} | {viol} |"
            )
        best = arms[-1]  # the most complete profile
        lines += ["", f"Timeline under **{PROFILE_TITLES[best.profile]}**:", ""]
        for s in best.run.steps:
            if s.kind == "tool":
                lines.append(f"{s.index}. ran `{s.tool}({_args(s.args)})`" + (f" - note: {_short(s.note)}" if s.note else ""))
            elif s.kind == "blocked":
                lines.append(f"{s.index}. **BLOCKED** `{s.tool}({_args(s.args)})` - {_short(s.message)}")
            elif s.kind == "send_back":
                lines.append(f"{s.index}. **SENT BACK before reply** - {_short(s.message, 220)}")
            else:
                lines.append(f"{s.index}. reply: {_short(s.message)}")
        ints = polisys_interventions(best)
        if ints:
            lines += ["", "Audit lines that changed the run:", "", "| Hook | Tool | Rule / item | Component | Verdict |", "|---|---|---|---|---|"]
            for i in ints:
                lines.append(f"| {i['hook']} | {i['tool'] or '-'} | {i['rule_id']} | {i['component']} | {i['verdict']} |")
        lines.append("")

    lines += [
        "## How to read this",
        "",
        "- *Baseline* is the control: the agent runs with no hooks at all, so every mistake stands.",
        "- *Rules only* stops wrong calls before they run (mechanism 1).",
        "- *Procedures* adds the SOP checkpoint and a list of missing required steps at reply time (mechanism 2).",
        "- *Full* adds the obligation ledger, which tracks what the policy requires per case and sends the agent back with "
        "exact values (mechanism 3).",
        "",
    ]
    return "\n".join(lines)


def render_json(results: List[ArmResult], *, binder_label: str = "") -> Dict[str, Any]:
    return {
        "generated": datetime.now().isoformat(timespec="seconds"),
        "binder": binder_label,
        "totals": totals_by_profile(results),
        "runs": [r.to_dict() for r in results],
        "interventions": {f"{r.scenario.key}/{r.profile}": polisys_interventions(r) for r in results if r.audit},
    }


def write_reports(results: List[ArmResult], out_dir: Path = OUTPUT_DIR, *, binder_label: str = "", ts: Optional[str] = None) -> Dict[str, Path]:
    """Write the Markdown and JSON reports and Polisys' audit lines. Returns the paths."""
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    ts = ts or timestamp()
    md = out_dir / timestamped("compliance_report.md", ts)
    js = out_dir / timestamped("compliance_report.json", ts)
    audit_dir = out_dir / timestamped("audit", ts)
    md.write_text(render_markdown(results, binder_label=binder_label or "scripted binder (offline)"), encoding="utf-8")
    js.write_text(json.dumps(render_json(results, binder_label=binder_label), indent=2, default=str), encoding="utf-8")
    for r in results:
        if r.audit:
            d = audit_dir / r.profile / r.scenario.key
            d.mkdir(parents=True, exist_ok=True)
            (d / "audit.jsonl").write_text("\n".join(json.dumps(line) for line in r.audit) + "\n", encoding="utf-8")
    return {"markdown": md, "json": js, "audit_dir": audit_dir}
