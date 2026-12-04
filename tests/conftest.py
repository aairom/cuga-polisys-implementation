"""Shared fixtures. Polisys writes audit files, so every runtime gets its own temp folder."""

import pytest
from polisys.hooks import HookRegistry

from loan_demo.backend import LoanBackend
from loan_demo.wiring import build_arm


@pytest.fixture
def make_registry(tmp_path):
    """``make_registry(profile, request)`` -> (registry, parts); the hooks are what a host would be given."""

    def make(profile, request="Please process loan application APP-1004 for Lena Ortiz."):
        parts = build_arm(profile, task_id=f"t-{profile}", request=request, out_dir=tmp_path / profile)
        reg = HookRegistry(parts.hooks)
        reg.session_start("t")
        reg.on_user_message(request, "t")
        return reg, parts

    return make


@pytest.fixture
def backend():
    return LoanBackend()
