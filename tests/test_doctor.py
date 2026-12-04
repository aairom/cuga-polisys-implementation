"""scripts/doctor.sh and scripts/run.sh: diagnose a broken environment, repair it, and run the demo.

The scripts are run against throw-away project folders (DOCTOR_PROJECT_DIR) so the real .venv is never touched.
"""

import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
DOCTOR = ROOT / "scripts" / "doctor.sh"
RUN = ROOT / "scripts" / "run.sh"

needs_venv = pytest.mark.skipif(not (ROOT / ".venv" / "bin" / "python").exists(), reason="project .venv not present")


def _doctor(project: Path, *args: str, setup: str = "true", extra_env: dict | None = None) -> subprocess.CompletedProcess:
    env = {**os.environ, "DOCTOR_PROJECT_DIR": str(project), "DOCTOR_SETUP": setup}
    env.pop("VIRTUAL_ENV", None)
    env.update(extra_env or {})
    return subprocess.run(["bash", str(DOCTOR), *args], capture_output=True, text=True, env=env, timeout=240)


@pytest.fixture
def project(tmp_path):
    """A minimal project folder: requirements.txt with a pin, and nothing else."""
    (tmp_path / "requirements.txt").write_text("polisys @ git+https://example.invalid/polisys.git@" + "a" * 40 + "\n")
    return tmp_path


def test_scripts_exist_and_are_executable():
    for script in (DOCTOR, RUN):
        assert script.exists() and os.access(script, os.X_OK), f"{script.name} must be executable"


def test_help_and_unknown_option():
    assert _doctor(ROOT, "--help").returncode == 0
    bad = _doctor(ROOT, "--bogus")
    assert bad.returncode == 2 and "unknown option" in bad.stderr


def test_missing_venv_is_reported_and_not_fixed_with_no_fix(project):
    r = _doctor(project, "--no-fix")
    assert r.returncode == 1
    assert "FAIL" in r.stdout and "virtual environment missing" in r.stdout
    assert "setup_env.sh --force" in r.stdout  # tells the user the fix


def test_missing_venv_is_repaired_when_the_setup_command_works(project):
    """The setup command stands in for setup_env.sh: it creates a venv that can run python."""
    setup = f'{sys.executable} -m venv .venv'
    r = _doctor(project, setup=setup)
    assert "FIXED  virtual environment rebuilt" in r.stdout
    # the venv now works but has no polisys, so the next check fails and the repair (same command) cannot add it
    assert "an import fails in .venv" in r.stdout
    assert r.returncode == 1


def test_failing_setup_command_is_reported_not_hidden(project):
    r = _doctor(project, setup="false")
    assert r.returncode == 1
    assert "repair command failed" in r.stdout


def test_broken_interpreter_is_detected(project):
    """A .venv whose python is a dangling link (the uv Python was removed or the folder was moved)."""
    (project / ".venv" / "bin").mkdir(parents=True)
    os.symlink("/nonexistent/python3", project / ".venv" / "bin" / "python")
    r = _doctor(project, "--no-fix")
    assert r.returncode == 1 and "interpreter is broken" in r.stdout


def test_wrong_active_virtualenv_is_warned_about(project):
    r = _doctor(project, "--no-fix", extra_env={"VIRTUAL_ENV": "/somewhere/else/.venv"})
    assert "another virtual environment is active" in r.stdout and "WARN" in r.stdout


@needs_venv
def test_healthy_project_passes_every_check():
    r = _doctor(ROOT, "--no-fix")
    assert r.returncode == 0, r.stdout + r.stderr
    for fragment in ("PASS   virtual environment", "PASS   imports", "PASS   polisys pinned commit",
                     "PASS   policy package validates", "PASS   demo smoke test", "doctor: healthy"):
        assert fragment in r.stdout, f"missing {fragment!r}\n{r.stdout}"
    assert "FAIL" not in r.stdout


@needs_venv
def test_run_script_uses_the_project_interpreter_whatever_python_is_on_path(tmp_path):
    """run.sh must work even when the shell's `python` is something else (here: a PATH with no python at all)."""
    env = {"HOME": os.environ.get("HOME", ""), "PATH": "/usr/bin:/bin"}
    r = subprocess.run(["bash", str(RUN), "-q", "--no-report", "-s", "s2", "-p", "full"], capture_output=True, text=True,
                       env=env, cwd=tmp_path, timeout=240)
    assert r.returncode == 0, r.stdout + r.stderr
    assert "Rules + procedures + obligation ledger" in r.stdout


@needs_venv
def test_run_demo_explains_a_missing_polisys_instead_of_a_bare_traceback(tmp_path):
    """A python without polisys (the original problem) gets a help text and exit code 3."""
    stub = tmp_path / "bin"
    stub.mkdir()
    (stub / "python").symlink_to(sys.executable)  # a python that is NOT the project venv: no polisys on its path
    env = {"HOME": os.environ.get("HOME", ""), "PATH": f"{stub}:/usr/bin:/bin", "PYTHONNOUSERSITE": "1"}
    probe = subprocess.run([str(stub / "python"), "-I", "-c", "import polisys"], capture_output=True, env=env)
    if probe.returncode == 0:
        pytest.skip("this interpreter can import polisys; cannot simulate the failure here")
    r = subprocess.run([str(stub / "python"), "-I", str(ROOT / "run_demo.py"), "-q"], capture_output=True, text=True, env=env)
    assert r.returncode == 3
    assert "cannot import 'polisys'" in r.stderr and "scripts/run.sh" in r.stderr and "Traceback" not in r.stderr


def test_check_environment_returns_help_text_only_when_polisys_is_missing(monkeypatch):
    import importlib.util

    import run_demo

    assert run_demo.check_environment() is None  # polisys is importable under pytest
    monkeypatch.setattr(importlib.util, "find_spec", lambda name: None)
    text = run_demo.check_environment()
    assert text and "polisys" in text and "doctor.sh" in text and sys.executable in text
