"""Optional: the same policy package and the same hooks, plugged into the CUGA Agent.

Polisys does not change at all. ``build_arm`` returns ``parts.hooks``; CUGA's ``CugaAgent(hooks=...)`` calls the same nine
hook names (``cuga.backend.hooks`` mirrors ``polisys.hooks``), wraps every tool for ``before_tool_call`` /
``after_tool_call``, and returns what the hooks did in ``InvokeResult.hook_events``.

Run (needs the CUGA agent and a model; both are optional for the rest of this repo)::

    uv pip install -e path/to/cuga-agent         # or: export PYTHONPATH=_sources/_x/cuga-agent-main/src
    python -m loan_demo.cuga_integration -s s2 -p full

The model comes from CUGA's own configuration (its ``.env`` / settings). This file reads nothing secret.
"""

from __future__ import annotations

import argparse
import asyncio
import importlib.util
import tempfile
from typing import Any, Dict, List, Optional

from loan_demo.backend import LoanBackend
from loan_demo.langchain_tools import build_loan_tools
from loan_demo.oracle import judge
from loan_demo.scenarios import get_scenario
from loan_demo.wiring import build_arm

SKIP_MESSAGE = (
    "CUGA agent is not importable - skipping. Install it (uv pip install -e <cuga-agent>) or set "
    "PYTHONPATH=_sources/_x/cuga-agent-main/src, then run again."
)


def cuga_available() -> bool:
    """True when ``cuga.sdk`` can be imported (``find_spec`` does not import the heavy package)."""
    try:
        return importlib.util.find_spec("cuga.sdk") is not None
    except (ImportError, ValueError):
        return False


def host_features() -> frozenset:
    """What CUGA's hook registry offers, to tell Polisys at build time (``polisys.hosts.cuga.host_features``)."""
    from polisys.hosts.cuga import host_features as _features

    return _features()


async def run_with_cuga(scenario_key: str = "s2", profile: str = "full", model: Any = None) -> Dict[str, Any]:
    """Run one scenario through a real ``CugaAgent`` with Polisys hooks. Returns a small result dict."""
    if not cuga_available():
        return {"skipped": True, "reason": SKIP_MESSAGE}
    from cuga.sdk import CugaAgent  # imported late: heavy, optional

    scenario = get_scenario(scenario_key)
    backend = LoanBackend()
    parts = build_arm(profile, task_id=f"cuga-{scenario_key}", request=scenario.request, out_dir=tempfile.mkdtemp())
    # The only line that connects Polisys to CUGA: the hook objects go into the agent.
    agent = CugaAgent(tools=build_loan_tools(backend), hooks=parts.hooks, model=model)
    result = await agent.invoke(scenario.request, thread_id=f"cuga-{scenario_key}")
    return {
        "skipped": False,
        "answer": getattr(result, "answer", ""),
        "hook_events": list(getattr(result, "hook_events", None) or []),
        "violations": [v.to_dict() for v in judge(backend.events)],
        "executed_tools": [e["tool"] for e in backend.events],
    }


def main(argv: Optional[List[str]] = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("-s", "--scenario", default="s2")
    ap.add_argument("-p", "--profile", default="full")
    args = ap.parse_args(argv)
    result = asyncio.run(run_with_cuga(args.scenario, args.profile))
    if result["skipped"]:
        print(result["reason"])
        return 0
    print(f"answer: {result['answer']}")
    print(f"executed tools: {result['executed_tools']}")
    blocked = [e for e in result["hook_events"] if e.get("outcome") == "block"]
    print(f"hook events: {len(result['hook_events'])}, blocked calls: {len(blocked)}")
    print(f"oracle violations: {[v['code'] for v in result['violations']] or 'none'}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
