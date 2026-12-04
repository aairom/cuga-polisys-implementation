"""The host loop: the order in which it calls the nine hooks, and what a block or a send-back does to the run."""

from typing import Any, Dict, List, Optional

from polisys.hooks import AgentHooks, HookResult

from loan_demo.backend import LoanBackend
from loan_demo.host import Action, LoanDeskHost, MAX_STEPS


class Recorder(AgentHooks):
    """A hook that records the order of hook calls and can block / send back on demand."""

    def __init__(self, block: Optional[str] = None, send_back: Optional[str] = None, note: Optional[str] = None):
        self.calls: List[str] = []
        self.block, self.send_back, self.note = block, send_back, note
        self.blocked_seen: List[str] = []

    def session_start(self, thread_id):
        self.calls.append("session_start")

    def on_user_message(self, message, thread_id):
        self.calls.append("on_user_message")

    def before_llm_call(self, thread_id):
        self.calls.append("before_llm_call")

    def after_llm_call(self, text):
        self.calls.append("after_llm_call")

    def before_tool_call(self, tool, args):
        self.calls.append(f"before_tool_call:{tool}")
        return self.block if tool == "approve_loan" else None

    def tool_blocked(self, tool, args, message):
        self.blocked_seen.append(tool)

    def after_tool_call(self, tool, args, result):
        self.calls.append(f"after_tool_call:{tool}")
        return self.note

    def before_reply(self, answer):
        self.calls.append("before_reply")
        if self.send_back and not getattr(self, "_sent", False):
            self._sent = True
            return HookResult(message=self.send_back)

    def on_task_end(self, answer):
        self.calls.append("on_task_end")


class Script:
    """An agent that plays a fixed list of actions, then replies; remembers every observation."""

    def __init__(self, *actions: Action):
        self.actions = list(actions)
        self.seen: List[Dict[str, Any]] = []
        self.notes: List[Optional[str]] = []

    def act(self, observation, policy_note=None):
        self.seen.append(observation)
        self.notes.append(policy_note)
        return self.actions.pop(0) if self.actions else Action(reply="done")


APPROVE = Action("approve_loan", {"application_id": "APP-1004", "amount": 12000, "rate_tier": "A", "term_months": 36})
GET = Action("get_application", {"application_id": "APP-1004"})


def test_hook_order_for_a_plain_run():
    rec, host = Recorder(), None
    host = LoanDeskHost(LoanBackend(), [rec])
    host.run(Script(GET), "req")
    assert rec.calls == [
        "session_start", "on_user_message",
        "before_llm_call", "after_llm_call", "before_tool_call:get_application", "after_tool_call:get_application",
        "before_llm_call", "after_llm_call", "before_reply", "on_task_end",
    ]


def test_a_blocked_call_never_reaches_the_backend_and_the_agent_sees_the_message():
    rec, backend = Recorder(block="NO: not allowed"), LoanBackend()
    agent = Script(APPROVE)
    result = LoanDeskHost(backend, [rec]).run(agent, "req")
    assert [e["tool"] for e in backend.events] == []  # the tool did not run
    assert result.blocked[0].message == "NO: not allowed" and rec.blocked_seen == ["approve_loan"]
    assert agent.seen[1] == {"type": "blocked", "tool": "approve_loan", "args": APPROVE.args, "message": "NO: not allowed"}
    assert "after_tool_call:approve_loan" not in rec.calls


def test_a_note_is_attached_next_to_the_result():
    agent = Script(GET)
    result = LoanDeskHost(LoanBackend(), [Recorder(note="remember X")]).run(agent, "req")
    assert result.notes[0].note == "remember X"
    assert agent.seen[1]["result"]["policy_note"] == "remember X"


def test_send_back_gives_the_agent_another_turn_before_the_reply():
    rec, agent = Recorder(send_back="You forgot the audit entry"), Script()
    result = LoanDeskHost(LoanBackend(), [rec]).run(agent, "req")
    assert [s.kind for s in result.steps] == ["send_back", "reply"]
    assert agent.seen[-1] == {"type": "send_back", "message": "You forgot the audit entry"}
    assert rec.calls.count("before_reply") == 2 and rec.calls[-1] == "on_task_end"


def test_send_backs_are_capped():
    class Always(AgentHooks):
        def before_reply(self, answer):
            return HookResult(message="again")

    result = LoanDeskHost(LoanBackend(), [Always()]).run(Script(), "req")
    assert len(result.send_backs) == 2 and result.steps[-1].kind == "reply"


def test_policy_note_from_before_llm_call_reaches_the_agent():
    class Brief(AgentHooks):
        def before_llm_call(self, thread_id):
            return HookResult(message="brief")

    agent = Script()
    LoanDeskHost(LoanBackend(), [Brief()]).run(agent, "req")
    assert agent.notes[0] == "brief"


def test_no_hooks_means_the_agent_runs_unsupervised():
    backend = LoanBackend()
    result = LoanDeskHost(backend, []).run(Script(APPROVE), "req")
    assert [e["tool"] for e in backend.events] == ["approve_loan"] and result.answer == "done"
    assert result.executed[0].result["status"] == "approved" and {e["outcome"] for e in result.hook_events} == {"observe"}  # nothing to say


def test_max_steps_stops_a_runaway_agent():
    class Forever:
        def act(self, observation, policy_note=None):
            return GET

    result = LoanDeskHost(LoanBackend(), []).run(Forever(), "req")
    assert result.stopped_by == "max_steps" and len(result.steps) == MAX_STEPS


def test_hook_events_are_collected_for_the_run():
    result = LoanDeskHost(LoanBackend(), [Recorder()]).run(Script(GET), "req")
    assert [e["hook"] for e in result.hook_events][:2] == ["session_start", "on_user_message"]
    assert result.hook_events[-1]["hook"] == "on_task_end"


def test_action_helpers():
    assert Action(reply="x").is_reply and not GET.is_reply
