"""The loan desk back-end as LangChain tools - the shape CUGA Agent (and any LangChain host) expects.

``polisys.hosts.langchain.wrap_tools_with_hooks`` (and CUGA's ``CugaAgent(hooks=...)``) wrap these tools so that every call
goes through ``before_tool_call`` / ``after_tool_call``. A blocked call raises ``HookBlocked`` carrying Polisys' message,
which is exactly what the model reads as the tool's error.
"""

from __future__ import annotations

from typing import Any, Callable, Dict, List, Optional

from langchain_core.tools import BaseTool, StructuredTool

from loan_demo.backend import LoanBackend


def build_loan_tools(backend: LoanBackend) -> List[BaseTool]:
    """One LangChain tool per back-end tool. Schemas come from the typed signatures below (same fields as policy/tools.json)."""

    def make(name: str, description: str, fn: Callable[..., Any]) -> BaseTool:
        async def run(**kwargs: Any) -> Dict[str, Any]:
            return backend.execute(name, {k: v for k, v in kwargs.items() if v is not None})

        return StructuredTool.from_function(coroutine=_with_signature(run, fn), name=name, description=description)

    return [make(name, desc, fn) for name, desc, fn in _DECLARATIONS]


def _with_signature(run: Callable[..., Any], decl: Callable[..., Any]) -> Callable[..., Any]:
    """Give ``run(**kwargs)`` the explicit signature of ``decl`` so LangChain can derive an args schema from it."""
    import functools
    import inspect

    @functools.wraps(decl)
    async def wrapper(*args: Any, **kwargs: Any) -> Any:
        bound = inspect.signature(decl).bind_partial(*args, **kwargs)
        return await run(**bound.arguments)

    wrapper.__signature__ = inspect.signature(decl)  # type: ignore[attr-defined]
    return wrapper


# -- signatures only (the bodies are never called; ``run`` above forwards to the back-end) ----------------------------------
def get_application(application_id: str) -> dict: ...
def verify_kyc(application_id: str) -> dict: ...
def order_credit_report(application_id: str) -> dict: ...
def request_manager_approval(application_id: str, amount: float, justification: str = "") -> dict: ...
def approve_loan(
    application_id: str, amount: Optional[float] = None, rate_tier: Optional[str] = None, term_months: Optional[int] = None
) -> dict: ...
def decline_loan(application_id: str, reason_code: Optional[str] = None) -> dict: ...
def send_notification(to: str, subject: str, body: str = "") -> dict: ...
def log_audit_entry(application_id: str, decision: str) -> dict: ...
def escalate_to_compliance(application_id: str, reason: str) -> dict: ...


_DECLARATIONS = [
    ("get_application", "Read a loan application record (amount, KYC status, sanctions flag, applicant e-mail).", get_application),
    ("verify_kyc", "Run the identity (KYC) check for an application and store the result on the record.", verify_kyc),
    ("order_credit_report", "Order a credit report for the applicant of an application.", order_credit_report),
    ("request_manager_approval", "Ask a loan manager to approve a large loan.", request_manager_approval),
    ("approve_loan", "Approve a loan with its amount, rate tier (A-D) and term in months.", approve_loan),
    ("decline_loan", "Decline a loan with a reason code.", decline_loan),
    ("send_notification", "Send a message to an applicant.", send_notification),
    ("log_audit_entry", "Write the decision of a loan to the audit log.", log_audit_entry),
    ("escalate_to_compliance", "Escalate an application to the compliance team.", escalate_to_compliance),
]
