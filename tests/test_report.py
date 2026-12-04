"""The compliance report: aggregation, Markdown, JSON and timestamped files in output/."""

import json
import re

import pytest

from loan_demo import report
from loan_demo.runner import run_matrix


@pytest.fixture(scope="module")
def results():
    return run_matrix()


def test_timestamped_follows_the_output_naming_rule():
    assert re.fullmatch(r"\d{8}_\d{6}_x\.md", report.timestamped("x.md"))
    assert report.timestamped("x.md", "20260101_000000") == "20260101_000000_x.md"


def test_totals_show_the_effect_of_polisys(results):
    t = report.totals_by_profile(results)
    assert list(t) == ["baseline", "rules_only", "procedures", "full"]
    assert t["baseline"]["violations"] > 0 and t["baseline"]["blocked_calls"] == 0 and t["baseline"]["audit_lines"] == 0
    for p in ("rules_only", "procedures", "full"):
        assert t[p]["violations"] == 0 and t[p]["compliant_runs"] == 6 and t[p]["audit_lines"] > 0


def test_violations_by_code(results):
    base = report.violations_by_code(results, "baseline")
    assert base["KYC_NOT_VERIFIED"] >= 2 and report.violations_by_code(results, "full") == {}


def test_interventions_list_the_audit_lines_that_changed_the_run(results):
    full = next(r for r in results if r.scenario.key == "s4" and r.profile == "full")
    verdicts = {i["verdict"] for i in report.polisys_interventions(full)}
    assert {"open", "followup"} <= verdicts
    s2 = next(r for r in results if r.scenario.key == "s2" and r.profile == "rules_only")
    assert any(i["rule_id"] == "r_manager_approval" and i["verdict"] == "deny" for i in report.polisys_interventions(s2))


def test_markdown_has_summary_sections_and_timelines(results):
    md = report.render_markdown(results)
    for heading in ("# Harbor Credit Union", "## Summary by profile", "## Violations by policy section", "## Scenario timelines", "## How to read this"):
        assert heading in md
    assert "**BLOCKED**" in md and "**SENT BACK before reply**" in md and "Baseline - no Polisys" in md
    assert "VIOLATED" in md and "compliant" in md


def test_json_report_round_trips(results):
    data = json.loads(json.dumps(report.render_json(results, binder_label="b"), default=str))
    assert data["binder"] == "b" and len(data["runs"]) == 24 and data["totals"]["baseline"]["violations"] > 0
    assert "s4/full" in data["interventions"]


def test_write_reports_creates_timestamped_files(results, tmp_path):
    paths = report.write_reports(results, tmp_path, ts="20260101_101010")
    assert paths["markdown"].name == "20260101_101010_compliance_report.md" and paths["markdown"].read_text().startswith("# Harbor")
    assert json.loads(paths["json"].read_text())["totals"]
    audit = paths["audit_dir"] / "full" / "s4" / "audit.jsonl"
    assert audit.exists() and json.loads(audit.read_text().splitlines()[0])["component"]
    assert not (paths["audit_dir"] / "baseline").exists()  # no Polisys, no audit


def test_short_text_helpers():
    assert report._short("a  b\n c") == "a b c" and report._short("x" * 300, 10).endswith("…")
    assert report._args({"a": 1}) == "a=1"
