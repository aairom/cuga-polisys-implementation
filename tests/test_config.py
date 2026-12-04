import os

from loan_demo.config import load_env, parse_env


def test_parse_env_ignores_comments_blanks_and_strips_quotes():
    assert parse_env('# c\n\nA=1\nB = "two"\nC=\'3\'\nnoequals\n') == {"A": "1", "B": "two", "C": "3"}


def test_load_env_sets_only_missing_non_empty_values(tmp_path, monkeypatch):
    f = tmp_path / ".env"
    f.write_text("DEMO_ONE=file\nDEMO_TWO=file\nDEMO_EMPTY=\n")
    monkeypatch.setenv("DEMO_TWO", "real")
    monkeypatch.delenv("DEMO_ONE", raising=False)
    monkeypatch.delenv("DEMO_EMPTY", raising=False)
    loaded = load_env(f)
    assert os.environ["DEMO_ONE"] == "file" and os.environ["DEMO_TWO"] == "real" and "DEMO_EMPTY" not in os.environ
    assert "DEMO_EMPTY" not in loaded
    monkeypatch.delenv("DEMO_ONE")


def test_missing_file_is_fine(tmp_path):
    assert load_env(tmp_path / "nope.env") == {}
