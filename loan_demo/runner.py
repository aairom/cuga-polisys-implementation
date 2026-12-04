"""Run one scenario under one profile and collect everything the report and the narrative need."""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional

from loan_demo.backend import LoanBackend, load_tool_specs
from loan_demo.host import LoanDeskHost, RunResult
from loan_demo.oracle import Violation, judge
from loan_demo.scenarios import SCENARIOS, Scenario
from loan_demo.wiring import PROFILES, build_arm


@dataclass
class ArmResult:
    """One (scenario, profile) run."""

    scenario: Scenario
    profile: str
    run: RunResult
    violations: List[Violation]
    audit: List[Dict[str, Any]] = field(default_factory=list)
    hooks: List[str] = field(default_factory=list)
    backend_events: List[Dict[str, Any]] = field(default_factory=list)

    @property
    def compliant(self) -> bool:
        return not self.violations

    def audit_by_verdict(self) -> Dict[str, int]:
        out: Dict[str, int] = {}
        for line in self.audit:
            out[line["verdict"]] = out.get(line["verdict"], 0) + 1
        return out

    def to_dict(self) -> Dict[str, Any]:
        return {
            "scenario": self.scenario.key,
            "application_id": self.scenario.application_id,
            "profile": self.profile,
            "hooks": self.hooks,
            "compliant": self.compliant,
            "violations": [v.to_dict() for v in self.violations],
            "blocked_calls": len(self.run.blocked),
            "send_backs": len(self.run.send_backs),
            "executed_calls": len(self.run.executed),
            "steps": len(self.run.steps),
            "answer": self.run.answer,
            "audit_lines": len(self.audit),
            "audit_verdicts": self.audit_by_verdict(),
        }


def run_arm(
    scenario: Scenario,
    profile: str,
    *,
    audit_root: Optional[Path] = None,
    agent_factory: Optional[Callable[[Scenario], Any]] = None,
) -> ArmResult:
    """Build a fresh back-end and a fresh Polisys runtime, host the agent, then let the oracle judge the executed calls."""
    backend = LoanBackend()
    out_dir = Path(audit_root) / profile / scenario.key if audit_root else None
    if out_dir:
        out_dir.mkdir(parents=True, exist_ok=True)
    parts = build_arm(profile, task_id=f"{scenario.key}-{profile}", request=scenario.request, out_dir=out_dir)
    host = LoanDeskHost(backend, parts.hooks, thread_id=f"{scenario.key}-{profile}")
    agent = agent_factory(scenario) if agent_factory else scenario.agent()
    run = host.run(agent, scenario.request)
    return ArmResult(
        scenario=scenario,
        profile=profile,
        run=run,
        violations=judge(backend.events),
        audit=list(parts.audit.lines) if parts.audit is not None else [],
        hooks=[type(h).__name__ for h in parts.hooks],
        backend_events=backend.events,
    )


def run_matrix(
    scenarios: Optional[List[Scenario]] = None,
    profiles: Optional[List[str]] = None,
    *,
    audit_root: Optional[Path] = None,
    agent_factory: Optional[Callable[[Scenario], Any]] = None,
) -> List[ArmResult]:
    return [
        run_arm(sc, p, audit_root=audit_root, agent_factory=agent_factory)
        for sc in (scenarios or SCENARIOS)
        for p in (profiles or PROFILES)
    ]


def read_audit_file(path: Path) -> List[Dict[str, Any]]:
    """Read an ``audit.jsonl`` written by Polisys (one JSON object per decision)."""
    return [json.loads(line) for line in Path(path).read_text(encoding="utf-8").splitlines() if line.strip()]


def llm_agent_factory(scenario: Scenario) -> Any:
    """An LLM-driven agent for the same scenario (needs ``LLM_BASE_URL`` / ``LLM_MODEL`` in ``.env``)."""
    from loan_demo.agents import LLMAgent

    return LLMAgent(load_tool_specs())
