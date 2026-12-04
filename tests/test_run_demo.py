"""The CLI: run_demo.py runs end to end and writes timestamped files."""

import json

import run_demo


def test_cli_runs_all_scenarios_and_prints_a_summary(capsys, tmp_path):
    assert run_demo.main(["--out", str(tmp_path)]) == 0
    out = capsys.readouterr().out
    assert "SUMMARY" in out and "Baseline - no Polisys" in out and "S4  Forgotten follow-up work" in out
    files = sorted(p.name for p in tmp_path.iterdir())
    assert any(n.endswith("_compliance_report.md") for n in files) and any(n.endswith("_audit") for n in files)
    report = next(tmp_path.glob("*_compliance_report.json"))
    assert json.loads(report.read_text())["totals"]["full"]["violations"] == 0


def test_cli_selects_scenario_and_profile_verbosely(capsys):
    assert run_demo.main(["-s", "s2", "-p", "rules_only", "-v", "--no-report"]) == 0
    out = capsys.readouterr().out
    assert "BLOCKED  approve_loan" in out and "request_manager_approval" in out and "Report :" not in out
    assert "S1" not in out


def test_cli_quiet_prints_only_the_summary(capsys):
    assert run_demo.main(["-q", "--no-report", "-p", "baseline", "-p", "full"]) == 0
    out = capsys.readouterr().out
    assert "SUMMARY" in out and "agent mistake" not in out


def test_llm_agent_without_configuration_is_a_clean_error(capsys, monkeypatch):
    for k in ("LLM_BASE_URL", "LLM_MODEL", "LLM_API_KEY"):
        monkeypatch.delenv(k, raising=False)
    monkeypatch.setattr(run_demo, "load_env", lambda path: {})
    assert run_demo.main(["--agent", "llm", "--no-report"]) == 2
    assert "needs LLM_BASE_URL" in capsys.readouterr().err


def test_clip():
    assert run_demo._clip("a\n b") == "a b" and len(run_demo._clip("x" * 500, 20)) == 20
