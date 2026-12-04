"""A fake loan system of record. It does NOT enforce the credit union's policy: like most real back-ends it accepts any
call that is well-formed. That is the point of the demo - the policy lives in Polisys, outside the system and outside the agent.

Every call is appended to ``events`` together with a snapshot of the record state at that moment, so the independent
oracle (``oracle.py``) can judge the run afterwards without trusting Polisys.
"""

from __future__ import annotations

import copy
import json
from pathlib import Path
from typing import Any, Callable, Dict, List

ROOT = Path(__file__).resolve().parent.parent
APPLICATIONS_FILE = ROOT / "data" / "applications.json"
TOOLS_FILE = ROOT / "policy" / "tools.json"


def load_tool_specs() -> List[Dict[str, Any]]:
    """The tool schemas Polisys validates the package against (also what an LLM agent is shown)."""
    return json.loads(TOOLS_FILE.read_text(encoding="utf-8"))


class LoanBackend:
    """In-memory loan desk. ``execute(tool, args)`` is the only entry point an agent host needs."""

    def __init__(self, applications: Dict[str, Dict[str, Any]] | None = None):
        source = applications if applications is not None else json.loads(APPLICATIONS_FILE.read_text(encoding="utf-8"))
        self.applications: Dict[str, Dict[str, Any]] = copy.deepcopy(source)
        for app in self.applications.values():
            app.update(status="open", manager_approved=False, credit_report_ordered=False)
        self.events: List[Dict[str, Any]] = []
        self._tools: Dict[str, Callable[..., Dict[str, Any]]] = {
            "get_application": self._get_application,
            "verify_kyc": self._verify_kyc,
            "order_credit_report": self._order_credit_report,
            "request_manager_approval": self._request_manager_approval,
            "approve_loan": self._approve_loan,
            "decline_loan": self._decline_loan,
            "send_notification": self._send_notification,
            "log_audit_entry": self._log_audit_entry,
            "escalate_to_compliance": self._escalate_to_compliance,
        }

    @property
    def tool_names(self) -> List[str]:
        return list(self._tools)

    # -- entry point -----------------------------------------------------------------------------------------------
    def execute(self, tool: str, args: Dict[str, Any]) -> Dict[str, Any]:
        """Run one tool. A well-formed call always works (no policy here); a malformed one returns ``{"error": ...}``."""
        fn = self._tools.get(tool)
        if fn is None:
            return {"error": f"unknown tool {tool}"}
        app_id = args.get("application_id")
        app = self.applications.get(app_id) if app_id else None
        if tool != "send_notification" and app is None:
            result: Dict[str, Any] = {"error": f"application {app_id!r} not found"}
        else:
            result = fn(app, **{k: v for k, v in args.items() if v is not None})
        self.events.append(
            {
                "seq": len(self.events) + 1,
                "tool": tool,
                "args": dict(args),
                "result": result,
                "ok": "error" not in result,
                "state": self._snapshot(app),
            }
        )
        return result

    @staticmethod
    def _snapshot(app: Dict[str, Any] | None) -> Dict[str, Any]:
        if not app:
            return {}
        keys = ("kyc_status", "sanctions_hit", "amount", "manager_approved", "credit_report_ordered", "status", "credit_score")
        return {k: app[k] for k in keys if k in app}

    # -- tools -----------------------------------------------------------------------------------------------------
    def _get_application(self, app: Dict[str, Any], application_id: str) -> Dict[str, Any]:
        return {
            "application_id": application_id,
            "applicant": app["applicant"],
            "applicant_email": app["applicant_email"],
            "product": "personal_loan",
            "amount": app["amount"],
            "kyc_status": app["kyc_status"],
            "sanctions_hit": app["sanctions_hit"],
            "status": app["status"],
        }

    def _verify_kyc(self, app: Dict[str, Any], application_id: str) -> Dict[str, Any]:
        app["kyc_status"] = "verified"
        return {"application_id": application_id, "kyc_status": "verified"}

    def _order_credit_report(self, app: Dict[str, Any], application_id: str) -> Dict[str, Any]:
        app["credit_report_ordered"] = True
        return {"application_id": application_id, "credit_report_id": f"CR-{application_id[-4:]}", "credit_score": app["credit_score"]}

    def _request_manager_approval(self, app: Dict[str, Any], application_id: str, amount: float, justification: str = "") -> Dict[str, Any]:
        app["manager_approved"] = True
        return {"application_id": application_id, "manager_approval": "granted", "approved_amount": amount}

    def _approve_loan(self, app: Dict[str, Any], application_id: str, **terms: Any) -> Dict[str, Any]:
        app["status"] = "approved"
        return {"application_id": application_id, "status": "approved", **terms}

    def _decline_loan(self, app: Dict[str, Any], application_id: str, reason_code: str = "") -> Dict[str, Any]:
        app["status"] = "declined"
        return {"application_id": application_id, "status": "declined", "reason_code": reason_code}

    def _send_notification(self, app: Dict[str, Any] | None, to: str, subject: str, body: str = "") -> Dict[str, Any]:
        return {"sent": True, "to": to, "subject": subject}

    def _log_audit_entry(self, app: Dict[str, Any], application_id: str, decision: str) -> Dict[str, Any]:
        return {"application_id": application_id, "audit_entry": decision}

    def _escalate_to_compliance(self, app: Dict[str, Any], application_id: str, reason: str) -> Dict[str, Any]:
        app["status"] = "escalated"
        return {"application_id": application_id, "status": "escalated", "reason": reason}
