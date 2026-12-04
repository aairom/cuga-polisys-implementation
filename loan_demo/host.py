"""A minimal agent host: the loop that owns the agent, the tools and - from Polisys - nothing but a list of hooks.

This file is the heart of the "decoupled" story. Read ``LoanDeskHost.run`` top to bottom: every ``self.hooks.<name>``
line is a place where Polisys can look at the run, and each one is the same nine-hook contract any host can implement
(CUGA's own agent loop calls the same names).

    session_start      -> a new conversation begins
    on_user_message    -> the request arrives
    before_llm_call    -> the host may add a policy note to the next model call
    after_llm_call     -> the model has answered (observe only)
    before_tool_call   -> RETURN A STRING TO BLOCK THE CALL: the tool does not run, the string goes back to the agent
    after_tool_call    -> a note about the call, attached next to its result
    before_reply       -> RETURN A MESSAGE TO SEND THE AGENT BACK: the agent is not done yet
    on_task_end        -> the run is over

Polisys never calls the agent and never calls a tool. The host calls Polisys. With zero hooks (the baseline arm) the very
same loop simply runs the agent unsupervised.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional, Protocol

from polisys.hooks import HookRegistry

from loan_demo.backend import LoanBackend

MAX_STEPS = 40
MAX_SEND_BACKS = 2  # the ledger itself also stops after two send-backs per request


# -- the agent contract -------------------------------------------------------------------------------------------------
@dataclass
class Action:
    """What an agent wants to do next: call a tool, or give its final reply."""

    tool: Optional[str] = None
    args: Dict[str, Any] = field(default_factory=dict)
    reply: Optional[str] = None

    @property
    def is_reply(self) -> bool:
        return self.tool is None


class Agent(Protocol):
    """Anything with ``act(observation, policy_note) -> Action`` can be hosted: a script, an LLM, a CUGA agent."""

    def act(self, observation: Dict[str, Any], policy_note: Optional[str] = None) -> Action: ...


# -- the result of one hosted run ---------------------------------------------------------------------------------------
@dataclass
class Step:
    index: int
    kind: str  # tool | blocked | reply | send_back
    tool: str = ""
    args: Dict[str, Any] = field(default_factory=dict)
    result: Any = None
    message: str = ""  # the Polisys text the agent saw (block reason, note, send-back)
    note: str = ""  # a note attached to a successful call


@dataclass
class RunResult:
    steps: List[Step] = field(default_factory=list)
    answer: str = ""
    hook_events: List[Dict[str, Any]] = field(default_factory=list)
    stopped_by: str = "reply"  # reply | max_steps

    @property
    def blocked(self) -> List[Step]:
        return [s for s in self.steps if s.kind == "blocked"]

    @property
    def send_backs(self) -> List[Step]:
        return [s for s in self.steps if s.kind == "send_back"]

    @property
    def notes(self) -> List[Step]:
        return [s for s in self.steps if s.kind == "tool" and s.note]

    @property
    def executed(self) -> List[Step]:
        return [s for s in self.steps if s.kind == "tool"]


class LoanDeskHost:
    """Runs an agent against the loan back-end, with Polisys hooks (possibly none) in the loop."""

    def __init__(self, backend: LoanBackend, hooks: Optional[List[Any]] = None, *, thread_id: str = "demo"):
        self.backend = backend
        self.hooks = HookRegistry(hooks or [])  # Polisys hooks go in; the registry fans every call out to them
        self.thread_id = thread_id

    def run(self, agent: Agent, request: str) -> RunResult:
        result = RunResult()
        self.hooks.start_run()
        self.hooks.session_start(self.thread_id)  # hook 1
        self.hooks.on_user_message(request, self.thread_id)  # hook 2

        observation: Dict[str, Any] = {"type": "start", "request": request}
        send_backs = 0
        for index in range(1, MAX_STEPS + 1):
            policy_note = self.hooks.before_llm_call(self.thread_id)  # hook 3: policy text for the next model call
            action = agent.act(observation, policy_note)
            self.hooks.after_llm_call(_describe(action))  # hook 4

            if action.is_reply:
                answer = action.reply or ""
                verdict = self.hooks.before_reply(answer)  # hook 8: may send the agent back
                if verdict.message and send_backs < MAX_SEND_BACKS:
                    send_backs += 1
                    result.steps.append(Step(index, "send_back", message=verdict.message))
                    observation = {"type": "send_back", "message": verdict.message}
                    continue
                result.steps.append(Step(index, "reply", message=answer))
                result.answer = answer
                self.hooks.on_task_end(answer)  # hook 9
                break

            blocked = self.hooks.before_tool_call(action.tool, action.args)  # hook 5: a string means "do not run it"
            if blocked:
                result.steps.append(Step(index, "blocked", action.tool, action.args, message=blocked))
                observation = {"type": "blocked", "tool": action.tool, "args": action.args, "message": blocked}
                continue

            output = self.backend.execute(action.tool, action.args)  # the real tool runs
            note = self.hooks.after_tool_call(action.tool, action.args, output)  # hook 6: a note about this call
            if note:
                output = self.hooks.attach_note(output, note)  # the note sits next to the result the agent reads
            result.steps.append(Step(index, "tool", action.tool, action.args, result=output, note=note or ""))
            observation = {"type": "result", "tool": action.tool, "args": action.args, "result": output}
        else:
            result.stopped_by = "max_steps"

        result.hook_events = self.hooks.run_events()
        return result


def _describe(action: Action) -> str:
    if action.is_reply:
        return f"reply: {action.reply or ''}"
    return f"call {action.tool} {json.dumps(action.args, sort_keys=True)}"
