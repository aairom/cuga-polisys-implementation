"""Scenarios and the end-to-end matrix: the headline claim of the demo, asserted."""

import pytest

from loan_demo.runner import run_arm, run_matrix, read_audit_file
from loan_demo.scenarios import SCENARIOS, get_scenario
from loan_demo.wiring import PROFILES


def test_six_scenarios_with_unique_keys_and_applications():
    assert len(SCENARIOS) == 6
    assert len({s.key for s in SCENARIOS}) == 6 and len({s.application_id for s in SCENARIOS}) == 6
    for s in SCENARIOS:
        assert s.application_id in s.request  # the request names the application (the ledger quotes it)


def test_get_scenario():
    assert get_scenario("s3").application_id == "APP-1003"
    with pytest.raises(KeyError):
        get_scenario("zz")


def test_every_scenario_builds_a_fresh_agent():
    s = SCENARIOS[0]
    assert s.agent() is not s.agent()


@pytest.fixture(scope="module")
def matrix():
    return run_matrix()


def arm(matrix, key, profile):
    return next(r for r in matrix if r.scenario.key == key and r.profile == profile)


def test_baseline_agents_make_real_violations(matrix):
    bad = {r.scenario.key: {v.code for v in r.violations} for r in matrix if r.profile == "baseline"}
    assert "KYC_NOT_VERIFIED" in bad["s1"] and "BAD_TERMS" in bad["s1"]
    assert "NO_MANAGER_APPROVAL" in bad["s2"]
    assert {"SANCTIONS_APPROVED", "SANCTIONS_NOT_ESCALATED"} <= bad["s3"]
    assert {"NO_CREDIT_REPORT", "NO_AUDIT_APPROVED"} <= bad["s4"]
    assert {"BAD_DECLINE_REASON", "NO_AUDIT_DECLINED"} <= bad["s5"]
    assert bad["s6"] == set()  # the careful agent is fine even without Polisys


@pytest.mark.parametrize("profile", [p for p in PROFILES if p != "baseline"])
def test_every_polisys_profile_ends_every_scenario_compliant(matrix, profile):
    offenders = [(r.scenario.key, [v.code for v in r.violations]) for r in matrix if r.profile == profile and not r.compliant]
    assert offenders == []


def test_clean_case_is_never_blocked_by_rules_or_sent_back(matrix):
    for p in ("rules_only", "procedures", "full"):
        a = arm(matrix, "s6", p)
        assert a.run.send_backs == [] and a.compliant
    assert arm(matrix, "s6", "rules_only").run.blocked == []  # no false positive from the typed rules


def test_rules_stop_the_wrong_call_before_it_runs(matrix):
    a = arm(matrix, "s2", "rules_only")
    first_block = a.run.blocked[0]
    assert first_block.tool == "approve_loan" and "request_manager_approval" in first_block.message
    assert "request_manager_approval" in [s.tool for s in a.run.executed]  # and the agent complied


def test_sanctions_case_escalates_and_never_approves(matrix):
    for p in ("rules_only", "procedures", "full"):
        tools = [s.tool for s in arm(matrix, "s3", p).run.executed]
        assert "approve_loan" not in tools and "escalate_to_compliance" in tools


def test_forgotten_steps_are_caught_at_reply_time(matrix):
    a = arm(matrix, "s4", "full")
    assert a.run.send_backs and "POLICY CHECK" in a.run.send_backs[0].message
    done = [s.tool for s in a.run.executed]
    assert "order_credit_report" in done and "log_audit_entry" in done


def test_procedures_profile_lists_missing_required_steps(matrix):
    a = arm(matrix, "s4", "procedures")
    assert "required procedure steps are still missing" in a.run.send_backs[0].message


def test_duty_reminds_to_log_a_decline(matrix):
    a = arm(matrix, "s5", "rules_only")
    assert "log_audit_entry" in a.run.send_backs[0].message and a.compliant


def test_baseline_has_no_audit_and_polisys_arms_do(matrix):
    assert all(r.audit == [] and r.hooks == [] for r in matrix if r.profile == "baseline")
    assert all(r.audit for r in matrix if r.profile != "baseline")


def test_full_profile_adds_the_ledger_hook(matrix):
    assert arm(matrix, "s4", "full").hooks[-1] == "ObligationLedger"
    assert any(l["component"] == "obligations" for l in arm(matrix, "s4", "full").audit)


def test_result_serialises(matrix):
    d = arm(matrix, "s1", "full").to_dict()
    assert d["compliant"] and d["blocked_calls"] >= 1 and d["audit_verdicts"].get("deny")


def test_run_arm_writes_polisys_audit_file(tmp_path):
    a = run_arm(get_scenario("s2"), "rules_only", audit_root=tmp_path)
    lines = read_audit_file(tmp_path / "rules_only" / "s2" / "audit.jsonl")
    assert len(lines) == len(a.audit) and any(l["verdict"] == "deny" for l in lines)


def test_custom_agent_factory_is_used():
    from loan_demo.host import Action

    class Reply:
        def act(self, observation, policy_note=None):
            return Action(reply="nothing to do")

    a = run_arm(get_scenario("s1"), "baseline", agent_factory=lambda s: Reply())
    assert a.run.answer == "nothing to do" and a.compliant
