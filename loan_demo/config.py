"""Tiny ``.env`` loader (no extra dependency). Real environment variables always win over the file."""

from __future__ import annotations

import os
from pathlib import Path
from typing import Dict


def parse_env(text: str) -> Dict[str, str]:
    out: Dict[str, str] = {}
    for raw in text.splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, _, value = line.partition("=")
        out[key.strip()] = value.strip().strip('"').strip("'")
    return out


def load_env(path: Path | str) -> Dict[str, str]:
    """Load ``path`` into ``os.environ`` (without overriding existing variables). Empty values are ignored."""
    p = Path(path)
    if not p.exists():
        return {}
    values = {k: v for k, v in parse_env(p.read_text(encoding="utf-8")).items() if v}
    for key, value in values.items():
        os.environ.setdefault(key, value)
    return values
