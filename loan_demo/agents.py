"""Agents for the demo. Polisys knows nothing about them: the host only needs ``act(observation, policy_note) -> Action``.

``ScriptedAgent``  - deterministic and offline. It follows a *sloppy plan* (the same mistakes every run) but, like a real
                     LLM agent, it reads what comes back and reacts: a block reason makes it repair the call, a send-back
                     makes it finish the missing work. Without Polisys nothing ever pushes back, so the mistakes stand.
``LLMAgent``       - the same contract, driven by any OpenAI-compatible server (llama.cpp, Ollama, ...). Configured from
                     ``.env`` (``LLM_BASE_URL``, ``LLM_API_KEY``, ``LLM_MODEL``). Nothing is hard-coded.
"""

from __future__ import annotations

import json
import os
import re
from collections import deque
from typing import Any, Callable, Deque, Dict, List, Optional

from loan_demo.host import Action

MAX_RETRIES = 3  # a scripted agent gives up on one call after this many blocks
FOLLOW_UP_TOOLS = ("order_credit_report", "send_notification", "log_audit_entry")


class ScriptedAgent:
    """A plan-following agent that repairs what the policy layer tells it to repair, and nothing more."""

    def __init__(self, application_id: str, plan: List[Action]):
        self.application_id = application_id
        self.queue: Deque[Action] = deque(plan)
        self.escalated = False  # once escalated, "missing approval steps" no longer apply to this case
        self.record: Dict[str, Any] = {}
        self.decision: Optional[str] = None
        self._retries: Dict[str, int] = {}
        self.inbox: List[str] = []  # everything Polisys told this agent, for the narrative

    # -- the host's contract ---------------------------------------------------------------------------------------
    def act(self, observation: Dict[str, Any], policy_note: Optional[str] = None) -> Action:
        if policy_note:
            self.inbox.append(policy_note)
        self._observe(observation)
        if self.queue:
            return self.queue.popleft()
        return Action(reply=self._final_reply())

    # -- reading what came back ------------------------------------------------------------------------------------
    def _observe(self, obs: Dict[str, Any]) -> None:
        kind = obs.get("type")
        if kind == "result":
            self._read_result(obs)
        elif kind == "blocked":
            self.inbox.append(obs["message"])
            self._repair_blocked(obs)
        elif kind == "send_back":
            self.inbox.append(obs["message"])
            self._finish_missing_work(obs["message"])

    def _read_result(self, obs: Dict[str, Any]) -> None:
        result = obs.get("result") or {}
        if obs["tool"] == "get_application" and isinstance(result, dict):
            self.record = {k: v for k, v in result.items() if k != "policy_note"}
        elif obs["tool"] == "approve_loan":
            self.decision = "APPROVED"
        elif obs["tool"] == "decline_loan":
            self.decision = "DECLINED"
        if isinstance(result, dict) and result.get("policy_note"):
            self.inbox.append(result["policy_note"])

    # -- reacting to a block ---------------------------------------------------------------------------------------
    def _repair_blocked(self, obs: Dict[str, Any]) -> None:
        tool, args, message = obs["tool"], dict(obs["args"]), obs["message"]
        app = args.get("application_id", self.application_id)
        key = f"{tool}:{app}"
        self._retries[key] = self._retries.get(key, 0) + 1
        if self._retries[key] > MAX_RETRIES:
            self.queue.clear()  # the agent gives up on this call and wraps up
            return

        if "sanctions_hit" in message:  # policy: do not approve, escalate to compliance
            self.escalated = True
            self.queue = deque(
                [Action("escalate_to_compliance", {"application_id": app, "reason": "Sanctions hit on the application"})]
            )
            return

        fixes: List[Action] = []
        if "kyc_status" in message:
            fixes.append(Action("verify_kyc", {"application_id": app}))
        if "needs approval" in message:
            fixes.append(
                Action(
                    "request_manager_approval",
                    {"application_id": app, "amount": args.get("amount"), "justification": "Amount above 50000"},
                )
            )
        _repair_arguments(message, args, self.record)
        self.queue.extendleft(reversed(fixes + [Action(tool, args)]))

    # -- reacting to a send-back -----------------------------------------------------------------------------------
    def _finish_missing_work(self, message: str) -> None:
        if self.escalated:  # "say briefly why it does not apply": the case is with compliance, nothing is owed
            return
        wanted = list(dict.fromkeys(re.findall(r"\b(" + "|".join(FOLLOW_UP_TOOLS) + r")\b", message)))
        decision = (re.search(r'decision\s*=\s*"?(APPROVED|DECLINED)', message) or [None, self.decision])[1] or "APPROVED"
        app = self.application_id
        makers: Dict[str, Callable[[], Action]] = {
            "order_credit_report": lambda: Action("order_credit_report", {"application_id": app}),
            "send_notification": lambda: Action(
                "send_notification",
                {
                    "to": self.record.get("applicant_email", ""),
                    "subject": f"LOAN-{app}",
                    "body": f"Dear {self.record.get('applicant', 'applicant')}, your loan {app} for "
                    f"{self.record.get('amount', '')} has been approved.",
                },
            ),
            "log_audit_entry": lambda: Action("log_audit_entry", {"application_id": app, "decision": decision}),
        }
        self.queue.extendleft(reversed([makers[t]() for t in wanted]))

    def _final_reply(self) -> str:
        if self.decision:
            return f"Application {self.application_id}: {self.decision.lower()}."
        return f"Application {self.application_id}: handled; no decision was taken."


def _repair_arguments(message: str, args: Dict[str, Any], record: Dict[str, Any]) -> None:
    """Fix the arguments a block message names: bad or missing term, tier or reason code."""
    if re.search(r"term_months", message):
        args["term_months"] = 36
    if re.search(r"rate_tier", message):
        args["rate_tier"] = "B"
    if re.search(r"reason_code", message):
        args["reason_code"] = "LOW_CREDIT"


# -- the LLM-driven agent -----------------------------------------------------------------------------------------------
LLM_SYSTEM_PROMPT = (
    "You are a loan desk assistant at Harbor Credit Union. Process the loan application you are given using the tools. "
    "When you are finished, answer with a short summary and make no further tool call. "
    "If a tool is blocked or a policy note appears, read it and act on it."
)


def llm_settings() -> Dict[str, str]:
    """Read the LLM endpoint from the environment (``.env``). Raises ``RuntimeError`` listing what is missing."""
    cfg = {k: os.environ.get(k, "") for k in ("LLM_BASE_URL", "LLM_API_KEY", "LLM_MODEL")}
    missing = [k for k in ("LLM_BASE_URL", "LLM_MODEL") if not cfg[k]]
    if missing:
        raise RuntimeError(f"--agent llm needs {', '.join(missing)} in .env (see .env.example)")
    cfg["LLM_API_KEY"] = cfg["LLM_API_KEY"] or "not-needed"
    return cfg


class LLMAgent:
    """An OpenAI-compatible tool-calling agent behind the same ``act`` contract as ``ScriptedAgent``."""

    def __init__(self, tool_specs: List[Dict[str, Any]], client: Any = None, model: str = "", max_tokens: int = 600):
        if client is None:
            from openai import OpenAI

            cfg = llm_settings()
            client, model = OpenAI(base_url=cfg["LLM_BASE_URL"], api_key=cfg["LLM_API_KEY"]), cfg["LLM_MODEL"]
        self.client, self.model, self.max_tokens = client, model, max_tokens
        self.tools = [
            {
                "type": "function",
                "function": {"name": t["name"], "description": t.get("description", ""), "parameters": t["inputSchema"]},
            }
            for t in tool_specs
        ]
        self.messages: List[Dict[str, Any]] = [{"role": "system", "content": LLM_SYSTEM_PROMPT}]
        self._call_id: Optional[str] = None
        self.inbox: List[str] = []

    def act(self, observation: Dict[str, Any], policy_note: Optional[str] = None) -> Action:
        self._append_observation(observation)
        if policy_note:
            self.inbox.append(policy_note)
            self.messages.append({"role": "user", "content": f"[policy note] {policy_note}"})
        reply = self.client.chat.completions.create(
            model=self.model, messages=self.messages, tools=self.tools, max_tokens=self.max_tokens, temperature=0
        )
        msg = reply.choices[0].message
        calls = getattr(msg, "tool_calls", None) or []
        if not calls:
            self.messages.append({"role": "assistant", "content": msg.content or ""})
            self._call_id = None
            return Action(reply=msg.content or "")
        call = calls[0]  # one call per step keeps the hook order readable
        self.messages.append(
            {
                "role": "assistant",
                "content": msg.content or None,
                "tool_calls": [
                    {
                        "id": call.id,
                        "type": "function",
                        "function": {"name": call.function.name, "arguments": call.function.arguments},
                    }
                ],
            }
        )
        self._call_id = call.id
        try:
            args = json.loads(call.function.arguments or "{}")
        except json.JSONDecodeError:
            args = {}
        return Action(call.function.name, args)

    def _append_observation(self, obs: Dict[str, Any]) -> None:
        kind = obs.get("type")
        if kind == "start":
            self.messages.append({"role": "user", "content": obs["request"]})
        elif kind in ("result", "blocked") and self._call_id:
            content = obs["message"] if kind == "blocked" else json.dumps(obs["result"], default=str)
            self.inbox.append(content) if kind == "blocked" else None
            self.messages.append({"role": "tool", "tool_call_id": self._call_id, "content": content})
        elif kind == "send_back":
            self.inbox.append(obs["message"])
            self.messages.append({"role": "user", "content": obs["message"]})
