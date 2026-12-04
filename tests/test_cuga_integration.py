"""CUGA is optional: without it the example skips cleanly. With it (PYTHONPATH=_sources/_x/cuga-agent-main/src) the
Polisys hooks are accepted by CUGA's own hook registry unchanged."""

import asyncio
import importlib.util

import pytest
from polisys.hooks import host_features_of

from loan_demo import cuga_integration as ci
from loan_demo.wiring import build_arm


def test_skips_cleanly_when_cuga_is_missing(monkeypatch, capsys):
    monkeypatch.setattr(ci, "cuga_available", lambda: False)
    assert asyncio.run(ci.run_with_cuga())["skipped"] is True
    assert ci.main([]) == 0 and "skipping" in capsys.readouterr().out


def test_cuga_available_matches_find_spec():
    expected = importlib.util.find_spec("cuga.sdk") is not None if importlib.util.find_spec("cuga") else False
    assert ci.cuga_available() == expected


def test_cuga_available_is_false_when_import_machinery_fails(monkeypatch):
    def boom(name):
        raise ImportError(name)

    monkeypatch.setattr(ci.importlib.util, "find_spec", boom)
    assert ci.cuga_available() is False


needs_cuga = pytest.mark.skipif(importlib.util.find_spec("cuga") is None, reason="cuga agent not installed")


@needs_cuga
def test_cuga_hook_registry_runs_the_polisys_hooks_unchanged(tmp_path):
    from cuga.backend.hooks import HookRegistry as CugaRegistry

    assert {"tool_blocked"} <= host_features_of(CugaRegistry)
    request = "Please process loan application APP-1002 for Omar Haddad."
    parts = build_arm("full", task_id="c", request=request, out_dir=tmp_path)
    reg = CugaRegistry(list(parts.hooks))
    reg.session_start("t")
    reg.on_user_message(request, "t")
    msg = reg.before_tool_call("approve_loan", {"application_id": "APP-1002", "amount": 75000, "rate_tier": "B", "term_months": 36})
    assert msg and "request_manager_approval" in msg


def test_host_features_is_empty_without_cuga():
    if importlib.util.find_spec("cuga") is None:
        assert ci.host_features() == frozenset()
