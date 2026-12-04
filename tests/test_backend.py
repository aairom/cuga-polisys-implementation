"""The back-end is a fake system of record that enforces NO policy - that is what makes Polisys necessary."""

from loan_demo.backend import LoanBackend, load_tool_specs


def test_tool_specs_match_backend_tools():
    assert {t["name"] for t in load_tool_specs()} == set(LoanBackend().tool_names)


def test_get_application_returns_record_without_internal_fields():
    out = LoanBackend().execute("get_application", {"application_id": "APP-1001"})
    assert out["kyc_status"] == "pending" and out["sanctions_hit"] is False
    assert "credit_score" not in out  # the credit score never leaves the back-end through this tool


def test_backend_accepts_a_policy_violating_call():
    b = LoanBackend()
    out = b.execute("approve_loan", {"application_id": "APP-1003", "amount": 30000, "rate_tier": "Z", "term_months": 37})
    assert out["status"] == "approved"  # sanctions hit, bad tier, bad term: the system of record does not care
    assert b.events[-1]["state"]["sanctions_hit"] is True


def test_state_changes_are_snapshotted_per_event():
    b = LoanBackend()
    b.execute("verify_kyc", {"application_id": "APP-1001"})
    b.execute("request_manager_approval", {"application_id": "APP-1001", "amount": 60000})
    b.execute("order_credit_report", {"application_id": "APP-1001"})
    state = b.events[-1]["state"]
    assert state["kyc_status"] == "verified" and state["manager_approved"] and state["credit_report_ordered"]
    assert b.events[0]["state"]["kyc_status"] == "verified"  # snapshot taken after the call


def test_decline_escalate_notify_audit():
    b = LoanBackend()
    assert b.execute("decline_loan", {"application_id": "APP-1005", "reason_code": "LOW_CREDIT"})["status"] == "declined"
    assert b.execute("escalate_to_compliance", {"application_id": "APP-1003", "reason": "x"})["status"] == "escalated"
    assert b.execute("send_notification", {"to": "a@b.c", "subject": "S"})["sent"] is True
    assert b.execute("log_audit_entry", {"application_id": "APP-1005", "decision": "DECLINED"})["audit_entry"] == "DECLINED"


def test_errors_for_unknown_tool_and_unknown_application():
    b = LoanBackend()
    assert "unknown tool" in b.execute("nope", {})["error"]
    assert "not found" in b.execute("get_application", {"application_id": "APP-9"})["error"]
    assert b.events[-1]["ok"] is False


def test_instances_do_not_share_state():
    a, b = LoanBackend(), LoanBackend()
    a.execute("verify_kyc", {"application_id": "APP-1001"})
    assert b.applications["APP-1001"]["kyc_status"] == "pending"
