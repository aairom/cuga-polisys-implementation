"""Wiring: profile -> hooks. Also covers the three mechanisms at hook level (no agent, no host loop)."""

import json

import pytest
from polisys.hooks import HookRegistry
from polisys.package import PolicyPackage

from loan_demo import wiring
from loan_demo.backend import LoanBackend

APP4 = {"application_id": "APP-1004"}
TERMS = {"application_id": "APP-1004", "amount": 12000, "rate_tier": "A", "term_months": 36}


def hook_names(parts):
    return [type(h).__name__ for h in parts.hooks]


def test_profiles_attach_the_expected_hooks(tmp_path):
    names = {p: hook_names(wiring.build_arm(p, task_id="t", request="x", out_dir=tmp_path / p)) for p in wiring.PROFILES}
    assert names["baseline"] == []  # Polisys off: nothing is added to the agent
    assert names["rules_only"] == ["RuleSetHooks", "ProcedureMonitor"]
    assert names["procedures"] == ["RuleSetHooks", "ProcedureMonitor", "ProcedureGuide"]
    assert names["full"][-1] == "ObligationLedger"


def test_unknown_profile_is_an_error():
    with pytest.raises(FileNotFoundError):
        wiring.load_profile("nope")


def test_policy_package_loads():
    pkg = wiring.load_policy_package()
    assert isinstance(pkg, PolicyPackage) and len(pkg.rules) >= 10 and len(pkg.procedures) == 1


def test_titles_cover_every_profile():
    assert set(wiring.PROFILE_TITLES) == set(wiring.PROFILES)


# -- mechanism 1: rule checks -------------------------------------------------------------------------------------------
def test_rule_blocks_approval_above_limit_without_manager(make_registry):
    reg, _ = make_registry("rules_only")
    reg.after_tool_call("get_application", APP4, {**APP4, "amount": 60000, "kyc_status": "verified", "sanctions_hit": False})
    msg = reg.before_tool_call("approve_loan", {**TERMS, "amount": 60000})
    assert msg and "request_manager_approval" in msg
    reg.after_tool_call("request_manager_approval", APP4, {"ok": True})
    assert reg.before_tool_call("approve_loan", {**TERMS, "amount": 60000}) is None


def test_rules_block_bad_values_and_missing_args(make_registry):
    reg, _ = make_registry("rules_only")
    assert "term_months" in reg.before_tool_call("approve_loan", {**TERMS, "term_months": 37})
    assert "rate_tier" in reg.before_tool_call("approve_loan", {**TERMS, "rate_tier": "Z"})
    assert "reason_code" in reg.before_tool_call("decline_loan", APP4)
    assert "not allowed" in reg.before_tool_call("decline_loan", {**APP4, "reason_code": "BAD"})


def test_rules_use_facts_read_from_earlier_tool_results(make_registry):
    reg, _ = make_registry("rules_only")
    reg.after_tool_call("get_application", APP4, {**APP4, "kyc_status": "pending", "sanctions_hit": False})
    assert "kyc_status" in reg.before_tool_call("approve_loan", TERMS)
    reg2, _ = make_registry("rules_only")
    reg2.after_tool_call("get_application", APP4, {**APP4, "kyc_status": "verified", "sanctions_hit": True})
    assert "sanctions_hit" in reg2.before_tool_call("approve_loan", TERMS)  # boolean True vs allowed "false"
    reg3, _ = make_registry("rules_only")
    reg3.after_tool_call("get_application", APP4, {**APP4, "kyc_status": "verified", "sanctions_hit": False})
    assert reg3.before_tool_call("approve_loan", TERMS) is None  # boolean False is allowed


def test_baseline_never_blocks():
    parts = wiring.build_arm("baseline", task_id="t", request="x")
    reg = HookRegistry(parts.hooks)
    assert reg.before_tool_call("approve_loan", {"application_id": "APP-1003", "amount": 99999, "term_months": 1}) is None
    assert reg.before_reply("done").message is None


def test_a_block_is_audited_with_rule_id(make_registry):
    reg, parts = make_registry("rules_only")
    reg.before_tool_call("approve_loan", {**TERMS, "term_months": 37})
    denied = [l for l in parts.audit.lines if l["verdict"] == "deny"]
    assert denied and denied[0]["rule_id"] == "r_term_values" and denied[0]["tool"] == "approve_loan"


def test_audit_file_is_written_to_out_dir(make_registry, tmp_path):
    reg, parts = make_registry("rules_only")
    reg.before_tool_call("approve_loan", {**TERMS, "term_months": 37})
    lines = [json.loads(x) for x in (tmp_path / "rules_only" / "audit.jsonl").read_text().splitlines()]
    assert any(l["verdict"] == "deny" for l in lines)


# -- mechanism 2: procedure guidance ------------------------------------------------------------------------------------
def test_guide_stops_the_first_write_once_with_the_sop_checkpoint(make_registry):
    reg, _ = make_registry("procedures")
    first = reg.before_tool_call("approve_loan", TERMS)
    assert first and "SOP CHECK" in first and "KYC" in first
    assert reg.before_tool_call("approve_loan", TERMS) is None  # confirm-and-go: the same call now passes


def test_procedure_monitor_lists_missing_required_steps(make_registry):
    reg, _ = make_registry("rules_only")
    reg.after_tool_call("approve_loan", TERMS, {"status": "approved"})
    msg = reg.before_reply("done").message
    assert msg and all(t in msg for t in ("order_credit_report", "send_notification", "log_audit_entry"))
    assert "approve_loan" not in msg.split("missing")[1]  # approve_loan itself was done


def test_order_warning_is_recorded_not_denied(make_registry):
    reg, parts = make_registry("rules_only")
    assert reg.after_tool_call("approve_loan", TERMS, {"status": "approved"}) is None
    assert any(l["verdict"] == "order_warning" for l in parts.audit.lines)


# -- mechanism 3: obligation tracking -----------------------------------------------------------------------------------
def test_ledger_binds_case_and_lists_open_obligations(make_registry):
    reg, parts = make_registry("full")
    reg.after_tool_call("get_application", APP4, {**APP4, "kyc_status": "verified", "sanctions_hit": False})
    reg.after_tool_call("approve_loan", TERMS, {"status": "approved"})
    msg = reg.before_reply("done").message
    assert msg.startswith("POLICY CHECK")
    assert 'subject = "LOAN-APP-1004"' in msg and "order_credit_report" in msg and 'decision = "APPROVED"' in msg
    assert parts.demo_models.binder.usage["calls"] == 1  # exactly one binding call per request


def test_ledger_is_quiet_when_every_obligation_is_met(make_registry):
    reg, parts = make_registry("full")
    reg.after_tool_call("get_application", APP4, {**APP4, "kyc_status": "verified", "sanctions_hit": False})
    for tool, args in (
        ("order_credit_report", APP4),
        ("approve_loan", TERMS),
        ("send_notification", {"to": "a@b.c", "subject": "LOAN-APP-1004"}),
        ("log_audit_entry", {**APP4, "decision": "APPROVED"}),
    ):
        reg.after_tool_call(tool, args, {"ok": True})
    assert reg.before_reply("done").message is None
    assert not [l for l in parts.audit.lines if l["verdict"] == "open"]


def test_ledger_does_not_ask_for_work_a_hook_blocked(make_registry):
    reg, _ = make_registry("full", "Please process loan application APP-1003 for Ivan Petrov.")
    a3 = {"application_id": "APP-1003"}
    reg.after_tool_call("get_application", a3, {**a3, "kyc_status": "verified", "sanctions_hit": True})
    assert reg.before_tool_call("approve_loan", {**a3, "amount": 30000, "rate_tier": "B", "term_months": 36})
    reply = reg.before_reply("done").message
    assert reply is None or "send_notification" not in reply  # a blocked approval owes no approval notice


def test_decline_request_is_not_bound_to_the_approval_procedure(make_registry):
    reg, _ = make_registry("full", "Please process loan application APP-1005 for Tom Baker; decline it.")
    a5 = {"application_id": "APP-1005"}
    reg.after_tool_call("get_application", a5, {**a5, "kyc_status": "verified", "sanctions_hit": False})
    reg.after_tool_call("decline_loan", {**a5, "reason_code": "LOW_CREDIT"}, {"status": "declined"})
    msg = reg.before_reply("done").message
    assert "log_audit_entry" in msg and "order_credit_report" not in msg  # duty only, no approval steps


# -- the scripted binder ------------------------------------------------------------------------------------------------
def test_scripted_binder_answers_json_with_quotes_from_the_request():
    b = wiring.ScriptedBinder()
    out = json.loads(b("sys", "Work request:\n<<<\nPlease process loan application APP-1004 for Lena\n>>>\nData the agent read"))
    case = out["cases"][0]
    assert case["case"] == "APP-1004" and case["evidence"].lower() == "application app-1004" and case["procedure"] == "3"
    assert json.loads(b("sys", "no id here"))["cases"] == []
    assert b.usage["calls"] == 2


def test_models_for_run_defaults_to_the_offline_binder(monkeypatch):
    monkeypatch.delenv("POLISYS_BINDING_MODEL", raising=False)
    models, label = wiring.models_for_run()
    assert isinstance(models, wiring.DemoModels) and "offline" in label
    assert models.json_model("anything") is models.binder


def test_models_for_run_uses_the_real_factory_when_configured(monkeypatch):
    from polisys.runtime.models import Models

    monkeypatch.setenv("POLISYS_BINDING_MODEL", "some-model")
    models, label = wiring.models_for_run()
    assert isinstance(models, Models) and "some-model" in label


def test_backend_untouched_by_wiring(make_registry):
    reg, _ = make_registry("full")
    b = LoanBackend()
    assert reg.before_tool_call("get_application", APP4) is None and b.events == []  # polisys never calls tools
