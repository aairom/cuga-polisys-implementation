"""The same back-end as LangChain tools, wrapped by Polisys' LangChain host glue (this is what CUGA does internally)."""

import asyncio

import pytest
from polisys.hooks import HookBlocked, HookRegistry
from polisys.hosts.langchain import wrap_tools_with_hooks

from loan_demo.backend import LoanBackend, load_tool_specs
from loan_demo.langchain_tools import build_loan_tools
from loan_demo.wiring import build_arm


def test_tools_match_the_policy_tool_specs():
    tools = {t.name: t for t in build_loan_tools(LoanBackend())}
    specs = {s["name"]: s for s in load_tool_specs()}
    assert set(tools) == set(specs)
    for name, spec in specs.items():
        assert set(tools[name].args) == set(spec["inputSchema"]["properties"])


def test_tool_calls_reach_the_backend():
    b = LoanBackend()
    tools = {t.name: t for t in build_loan_tools(b)}
    out = asyncio.run(tools["verify_kyc"].ainvoke({"application_id": "APP-1001"}))
    assert out["kyc_status"] == "verified" and b.events[-1]["tool"] == "verify_kyc"


def test_optional_arguments_are_dropped_when_unset():
    b = LoanBackend()
    tools = {t.name: t for t in build_loan_tools(b)}
    asyncio.run(tools["decline_loan"].ainvoke({"application_id": "APP-1005"}))
    assert b.events[-1]["args"] == {"application_id": "APP-1005"}


def test_polisys_wrapper_raises_hookblocked_before_the_backend(tmp_path):
    b = LoanBackend()
    parts = build_arm("rules_only", task_id="lc", request="r", out_dir=tmp_path)
    wrapped = {t.name: t for t in wrap_tools_with_hooks(build_loan_tools(b), HookRegistry(parts.hooks))}

    async def go():
        await wrapped["get_application"].ainvoke({"application_id": "APP-1002"})
        with pytest.raises(HookBlocked, match="request_manager_approval"):
            await wrapped["approve_loan"].ainvoke({"application_id": "APP-1002", "amount": 75000, "rate_tier": "B", "term_months": 36})

    asyncio.run(go())
    assert [e["tool"] for e in b.events] == ["get_application"]  # the blocked approval never ran
