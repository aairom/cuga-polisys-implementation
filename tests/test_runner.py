import pytest

from loan_demo.runner import llm_agent_factory, run_arm
from loan_demo.scenarios import get_scenario


def test_run_arm_judges_executed_calls_not_attempted_ones():
    base = run_arm(get_scenario("s3"), "baseline")
    guarded = run_arm(get_scenario("s3"), "rules_only")
    assert not base.compliant and guarded.compliant
    assert [e["tool"] for e in guarded.backend_events].count("approve_loan") == 0  # blocked before the back-end


def test_each_arm_gets_a_fresh_backend():
    a, b = run_arm(get_scenario("s1"), "baseline"), run_arm(get_scenario("s1"), "baseline")
    assert a.backend_events is not b.backend_events and len(a.backend_events) == len(b.backend_events)


def test_audit_verdict_counts():
    arm = run_arm(get_scenario("s1"), "rules_only")
    counts = arm.audit_by_verdict()
    assert counts.get("deny", 0) >= 1 and counts.get("allow", 0) >= 1


def test_llm_agent_factory_requires_configuration(monkeypatch):
    for k in ("LLM_BASE_URL", "LLM_MODEL", "LLM_API_KEY"):
        monkeypatch.delenv(k, raising=False)
    with pytest.raises(RuntimeError):
        llm_agent_factory(get_scenario("s1"))


def test_llm_agent_factory_builds_an_agent_when_configured(monkeypatch):
    monkeypatch.setenv("LLM_BASE_URL", "http://localhost:1/v1")
    monkeypatch.setenv("LLM_MODEL", "m")
    agent = llm_agent_factory(get_scenario("s1"))
    assert agent.model == "m" and len(agent.tools) == 9
