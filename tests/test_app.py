"""The Streamlit viewer renders without errors for every scenario (Streamlit's own headless test harness)."""

import pytest
from pathlib import Path

from streamlit.testing.v1 import AppTest

import app
from loan_demo.runner import run_arm
from loan_demo.scenarios import get_scenario

APP = str(Path(__file__).resolve().parent.parent / "app.py")


def test_app_renders_the_default_scenario():
    at = AppTest.from_file(APP, default_timeout=30).run()
    assert not at.exception
    assert [m.label for m in at.metric] == ["Oracle violations"] * 4
    assert at.metric[0].value != "0" and at.metric[3].value == "0"  # baseline violates, full does not


@pytest.mark.parametrize("key", ["s1", "s3", "s4", "s5", "s6"])
def test_app_renders_every_scenario(key):
    at = AppTest.from_file(APP, default_timeout=30).run()
    at.sidebar.selectbox[0].set_value(key).run()
    assert not at.exception and len(at.metric) == 4


def test_render_timeline_covers_each_step_kind():
    arm = run_arm(get_scenario("s4"), "full")  # has run, blocked, send_back and reply steps
    assert {s.kind for s in arm.run.steps} >= {"tool", "blocked", "send_back", "reply"}
    app.render_timeline(arm)  # outside a script run Streamlit commands are no-ops; it must not raise
