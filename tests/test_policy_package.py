"""The compiled policy package is valid against the tool schemas, and the policy source says what the demo claims."""

import json
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
POLISYS = Path(sys.executable).parent / "polisys"


@pytest.mark.skipif(not POLISYS.exists(), reason="polisys CLI not in this environment")
def test_polisys_validate_reports_no_errors_or_warnings():
    out = subprocess.run(
        [str(POLISYS), "validate", "policy/package.json", "--tools", "policy/tools.json"],
        cwd=ROOT, capture_output=True, text=True, timeout=60,
    )
    assert out.returncode == 0, out.stdout + out.stderr
    assert "0 errors, 0 warnings" in out.stdout


def test_package_has_the_three_mechanisms():
    pkg = json.loads((ROOT / "policy" / "package.json").read_text())
    rules = {r["id"]: r for r in pkg["rules"]}
    assert {"deny"} <= {r.get("level") for r in rules.values()}  # rule checks
    assert pkg["procedures"] and len(pkg["procedures"][0]["steps"]) >= 7  # procedure guidance
    assert {o["id"] for o in pkg["obligations"]} == {"ob_credit_report", "ob_notice", "ob_audit_approved"}  # obligations
    assert {r["rule"]["type"] for r in rules.values()} >= {"required_args", "allowed_values", "threshold", "reference_status", "duty", "verify", "guidance"}


def test_every_rule_quote_is_in_the_policy_document():
    text = " ".join((ROOT / "policy" / "loan_policy.md").read_text().split())
    pkg = json.loads((ROOT / "policy" / "package.json").read_text())
    for rule in pkg["rules"]:
        if rule.get("quote"):
            assert " ".join(rule["quote"].split()) in text, rule["id"]


def test_tool_specs_are_well_formed():
    for spec in json.loads((ROOT / "policy" / "tools.json").read_text()):
        assert spec["name"] and spec["inputSchema"]["type"] == "object" and spec["description"]


def test_profiles_dir_has_one_yaml_per_profile():
    from loan_demo.wiring import PROFILES, PROFILES_DIR

    assert {p.stem for p in PROFILES_DIR.glob("*.yaml")} == set(PROFILES)
