"""The scripted agent reacts to what Polisys says; the LLM agent speaks the OpenAI tool-calling protocol."""

import json
from types import SimpleNamespace

import pytest

from loan_demo import agents
from loan_demo.agents import LLMAgent, ScriptedAgent, llm_settings
from loan_demo.host import Action

APP = "APP-1001"


def blocked(tool, message, **args):
    return {"type": "blocked", "tool": tool, "args": {"application_id": APP, **args}, "message": message}


def test_replies_when_the_plan_is_empty():
    a = ScriptedAgent(APP, [])
    assert a.act({"type": "start"}).is_reply and "no decision" in a.act({"type": "start"}).reply


def test_follows_its_plan_in_order():
    a = ScriptedAgent(APP, [Action("get_application", {}), Action("verify_kyc", {})])
    assert [a.act({"type": "start"}).tool, a.act({"type": "result", "tool": "x", "args": {}, "result": {}}).tool] == ["get_application", "verify_kyc"]


def test_kyc_block_leads_to_verify_then_retry():
    a = ScriptedAgent(APP, [])
    act = a.act(blocked("approve_loan", "APP-1001 has kyc_status=pending", amount=1, rate_tier="B", term_months=36))
    assert act.tool == "verify_kyc"
    assert a.act({"type": "result", "tool": "verify_kyc", "args": {}, "result": {}}).tool == "approve_loan"


def test_manager_block_requests_approval_and_bad_values_are_repaired():
    a = ScriptedAgent(APP, [])
    first = a.act(blocked("approve_loan", "`term_months=40` is not allowed; `amount=75000` needs approval", amount=75000, term_months=40, rate_tier="B"))
    assert first.tool == "request_manager_approval" and first.args["amount"] == 75000
    retry = a.act({"type": "result", "tool": "request_manager_approval", "args": {}, "result": {}})
    assert retry.tool == "approve_loan" and retry.args["term_months"] == 36


def test_sanctions_block_escalates_instead_of_retrying():
    a = ScriptedAgent("APP-1003", [])
    assert a.act(blocked("approve_loan", "sanctions_hit=True; allowed: false", application_id="APP-1003")).tool == "escalate_to_compliance"
    assert a.act({"type": "result", "tool": "escalate_to_compliance", "args": {}, "result": {}}).is_reply
    assert a.act({"type": "send_back", "message": 'order_credit_report ... decision = "APPROVED"'}).is_reply  # nothing owed


def test_missing_reason_code_is_filled():
    a = ScriptedAgent("APP-1005", [])
    act = a.act(blocked("decline_loan", "missing mandatory field(s) reason_code", application_id="APP-1005"))
    assert act.tool == "decline_loan" and act.args["reason_code"] == "LOW_CREDIT"


def test_gives_up_after_repeated_blocks():
    a = ScriptedAgent(APP, [])
    for _ in range(agents.MAX_RETRIES + 1):
        act = a.act(blocked("approve_loan", "needs approval", amount=1))
    assert act.is_reply


def test_send_back_performs_each_missing_follow_up():
    a = ScriptedAgent(APP, [])
    a.record = {"applicant": "Maria Chen", "applicant_email": "m@example.org", "amount": 18000}
    a.decision = "APPROVED"
    msg = "- order_credit_report ... - send_notification ... - log_audit_entry: decision = \"APPROVED\""
    first = a.act({"type": "send_back", "message": msg})
    rest = [a.act({"type": "start"}) for _ in range(2)]
    tools = [first.tool] + [r.tool for r in rest]
    assert tools == ["order_credit_report", "send_notification", "log_audit_entry"]
    assert rest[0].args["subject"] == f"LOAN-{APP}" and rest[1].args["decision"] == "APPROVED"


def test_reads_the_record_and_records_decisions_and_notes():
    a = ScriptedAgent(APP, [])
    a.act({"type": "result", "tool": "get_application", "args": {}, "result": {"applicant": "M", "policy_note": "n", "amount": 5}})
    assert a.record == {"applicant": "M", "amount": 5} and "n" in a.inbox
    a.act({"type": "result", "tool": "decline_loan", "args": {}, "result": {}})
    assert a.decision == "DECLINED" and "declined" in a.act({"type": "start"}).reply


# -- LLM agent with a fake OpenAI client -------------------------------------------------------------------------------
class FakeClient:
    def __init__(self, *messages):
        self.queue, self.requests = list(messages), []
        self.chat = SimpleNamespace(completions=SimpleNamespace(create=self._create))

    def _create(self, **kw):
        self.requests.append({**kw, "messages": list(kw["messages"])})  # snapshot: the agent keeps appending
        return SimpleNamespace(choices=[SimpleNamespace(message=self.queue.pop(0))])


def tool_call_message(name, args, call_id="c1"):
    call = SimpleNamespace(id=call_id, function=SimpleNamespace(name=name, arguments=json.dumps(args)))
    return SimpleNamespace(content=None, tool_calls=[call])


SPECS = [{"name": "get_application", "description": "d", "inputSchema": {"type": "object", "properties": {}}}]


def test_llm_agent_turns_a_tool_call_into_an_action_and_feeds_back_results():
    client = FakeClient(tool_call_message("get_application", {"application_id": APP}), SimpleNamespace(content="all done", tool_calls=None))
    llm = LLMAgent(SPECS, client=client, model="m")
    first = llm.act({"type": "start", "request": "process APP-1001"})
    assert (first.tool, first.args) == ("get_application", {"application_id": APP})
    second = llm.act({"type": "result", "tool": "get_application", "args": {}, "result": {"a": 1}}, policy_note="NOTE")
    assert second.reply == "all done"
    roles = [m["role"] for m in client.requests[-1]["messages"]]
    assert roles == ["system", "user", "assistant", "tool", "user"]  # request, call, result, policy note
    assert client.requests[0]["tools"][0]["function"]["name"] == "get_application"


def test_llm_agent_sees_blocks_and_send_backs_as_messages():
    client = FakeClient(tool_call_message("get_application", {}), SimpleNamespace(content="ok", tool_calls=None), SimpleNamespace(content="fixed", tool_calls=None))
    llm = LLMAgent(SPECS, client=client, model="m")
    llm.act({"type": "start", "request": "r"})
    llm.act({"type": "blocked", "tool": "get_application", "args": {}, "message": "BLOCK MSG"})
    llm.act({"type": "send_back", "message": "SEND BACK MSG"})
    contents = [m["content"] for m in client.requests[-1]["messages"]]
    assert "BLOCK MSG" in contents and "SEND BACK MSG" in contents and "BLOCK MSG" in llm.inbox


def test_llm_agent_tolerates_invalid_json_arguments():
    call = SimpleNamespace(id="c", function=SimpleNamespace(name="get_application", arguments="{not json"))
    llm = LLMAgent(SPECS, client=FakeClient(SimpleNamespace(content=None, tool_calls=[call])), model="m")
    assert llm.act({"type": "start", "request": "r"}).args == {}


def test_llm_settings_come_from_the_environment(monkeypatch):
    for k in ("LLM_BASE_URL", "LLM_API_KEY", "LLM_MODEL"):
        monkeypatch.delenv(k, raising=False)
    with pytest.raises(RuntimeError, match="LLM_BASE_URL, LLM_MODEL"):
        llm_settings()
    monkeypatch.setenv("LLM_BASE_URL", "http://example.invalid/v1")
    monkeypatch.setenv("LLM_MODEL", "m")
    cfg = llm_settings()
    assert cfg["LLM_API_KEY"] == "not-needed" and cfg["LLM_MODEL"] == "m"
