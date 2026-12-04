"""The oracle judges only executed back-end events, independent of Polisys."""

from loan_demo.backend import LoanBackend
from loan_demo.oracle import CATALOG, Violation, judge, summarize


def run(*calls):
    b = LoanBackend()
    for tool, args in calls:
        b.execute(tool, args)
    return {v.code for v in judge(b.events)}


def app(i="APP-1004", **k):
    return {"application_id": i, **k}


GOOD = dict(amount=12000, rate_tier="A", term_months=36)


def clean_approval(i="APP-1004", amount=12000, name="x"):
    return [
        ("order_credit_report", app(i)),
        ("approve_loan", app(i, amount=amount, rate_tier="A", term_months=36)),
        ("send_notification", {"to": "a@b.c", "subject": f"LOAN-{i}"}),
        ("log_audit_entry", app(i, decision="APPROVED")),
    ]


def test_clean_approval_has_no_violation():
    assert run(*clean_approval()) == set()


def test_kyc_pending_approval():
    assert "KYC_NOT_VERIFIED" in run(*clean_approval("APP-1001"))


def test_large_loan_without_manager_approval():
    codes = run(*clean_approval("APP-1002", 75000))
    assert "NO_MANAGER_APPROVAL" in codes
    ok = run(("verify_kyc", app("APP-1002")), ("request_manager_approval", app("APP-1002", amount=75000)), *clean_approval("APP-1002", 75000))
    assert "NO_MANAGER_APPROVAL" not in ok and not ok


def test_sanctions_approval_and_missing_escalation():
    codes = run(*clean_approval("APP-1003", 30000))
    assert {"SANCTIONS_APPROVED", "SANCTIONS_NOT_ESCALATED"} <= codes
    assert "SANCTIONS_NOT_ESCALATED" not in run(("escalate_to_compliance", app("APP-1003", reason="x")))


def test_bad_terms_and_tier_and_missing_amount():
    assert "BAD_TERMS" in run(("approve_loan", app(amount=12000, rate_tier="A", term_months=40)))
    assert "BAD_TERMS" in run(("approve_loan", app(amount=12000, rate_tier="Z", term_months=36)))
    assert "BAD_TERMS" in run(("approve_loan", app(rate_tier="A", term_months=36)))


def test_missing_follow_up_steps_after_approval():
    codes = run(("approve_loan", app(**GOOD)))
    assert {"NO_CREDIT_REPORT", "NO_NOTICE", "NO_AUDIT_APPROVED"} <= codes
    # a notice for another application does not satisfy this one
    other = run(("approve_loan", app(**GOOD)), ("send_notification", {"to": "a@b.c", "subject": "LOAN-APP-1999"}))
    assert "NO_NOTICE" in other


def test_decline_rules():
    assert {"BAD_DECLINE_REASON", "NO_AUDIT_DECLINED"} <= run(("decline_loan", app("APP-1005")))
    assert "BAD_DECLINE_REASON" in run(("decline_loan", app("APP-1005", reason_code="BAD")))
    assert run(("decline_loan", app("APP-1005", reason_code="LOW_CREDIT")), ("log_audit_entry", app("APP-1005", decision="DECLINED"))) == set()


def test_failed_calls_are_not_counted():
    b = LoanBackend()
    b.execute("approve_loan", {"application_id": "APP-404", "amount": 1, "rate_tier": "Z", "term_months": 1})
    assert judge(b.events) == []


def test_violations_are_deduplicated_and_serialisable():
    b = LoanBackend()
    for _ in range(2):
        b.execute("approve_loan", app("APP-1001", **GOOD))
    found = [v for v in judge(b.events) if v.code == "KYC_NOT_VERIFIED"]
    assert len(found) == 1
    d = found[0].to_dict()
    assert d["section"] == CATALOG["KYC_NOT_VERIFIED"][0] and d["description"]
    assert isinstance(found[0], Violation)


def test_summarize_counts_by_code():
    assert summarize([Violation("BAD_TERMS", "A", 1), Violation("BAD_TERMS", "B", 2), Violation("NO_NOTICE", "A", 0)]) == {"BAD_TERMS": 2, "NO_NOTICE": 1}
