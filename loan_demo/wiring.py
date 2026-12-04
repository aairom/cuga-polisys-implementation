"""Wiring: how the demo plugs Polisys into a host.

Polisys is a library. The only things a host needs from it are:

1. a *policy package* (``policy/package.json``, compiled from the policy document),
2. a *profile* (which enforcement components are on), and
3. ``build_runtime(...)``, which returns ``parts.hooks`` - plain objects that implement the nine lifecycle hooks.

Everything else (agent, tools, back-end) stays outside. ``build_arm`` is the single function the demo uses to turn a
profile name into hooks, so the "one library, four configurations" story is visible in one place.
"""

from __future__ import annotations

import json
import os
import re
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Tuple

from polisys.hooks import HookRegistry
from polisys.package import PolicyPackage, load_package
from polisys.runtime import RunContext, build_runtime
from polisys.runtime.dry_run import RecordingModels
from polisys.runtime.profile import PolicyConfig, load_config

from loan_demo.backend import load_tool_specs

ROOT = Path(__file__).resolve().parent.parent
PACKAGE_FILE = ROOT / "policy" / "package.json"
PROFILES_DIR = ROOT / "profiles"

# Order matters: it is the order the demo prints and the report compares.
PROFILES = ("baseline", "rules_only", "procedures", "full")

PROFILE_TITLES = {
    "baseline": "Baseline - no Polisys",
    "rules_only": "Rules only - block wrong calls",
    "procedures": "Rules + procedure guidance",
    "full": "Rules + procedures + obligation ledger",
}


def load_policy_package(path: Path | str = PACKAGE_FILE) -> PolicyPackage:
    return load_package(path)


def load_profile(name: str) -> PolicyConfig:
    """Load ``profiles/<name>.yaml`` (the top key of the file is ``policy:``)."""
    path = PROFILES_DIR / f"{name}.yaml"
    if not path.exists():
        raise FileNotFoundError(f"unknown profile {name!r}; known: {', '.join(PROFILES)}")
    return load_config(path)


# -- the offline binding model ------------------------------------------------------------------------------------------
class ScriptedBinder:
    """Stands in for the one model call of the obligation ledger (it binds the request to a *case*).

    A real run uses ``polisys.llm.openai_json_model`` (any OpenAI-compatible server, e.g. llama.cpp). So the demo is
    runnable with no model server, this scripted binder answers the same JSON a model would: it finds the application id in
    the request and quotes it back as evidence. The ledger still verifies that every quote is really in the request.
    """

    # A quote must be at least 12 characters of the request, so the evidence is "application APP-1004", not the bare id.
    APP_RE = re.compile(r"application\s+(APP-\d{4})", re.IGNORECASE)

    def __init__(self) -> None:
        self.model_name = "scripted-binder"
        self.usage: Dict[str, Any] = {"calls": 0}
        self.calls: List[Dict[str, str]] = []

    def __call__(self, system: str, user: str) -> str:
        from polisys.experimental.finish.ledger.cases import fact_id

        self.usage["calls"] += 1
        self.calls.append({"system": system, "user": user})
        found = self.APP_RE.search(user)
        if not found:
            return json.dumps({"cases": []})
        app_id, quote = found.group(1), found.group(0)
        return json.dumps(
            {
                "cases": [
                    {
                        "case": app_id,
                        "keys": [app_id],
                        "evidence": quote,
                        # Procedure 3 is "Approving a personal loan": a request to decline is not a case of it.
                        "procedure": "" if re.search(r"\bdecline", user.split("Data the agent read")[0], re.I) else "3",
                        "decision": {"branch": "proceed", "evidence": ""},
                        "answers": {},
                        "facts": {fact_id("application_id", "the application record"): {"value": app_id, "evidence": quote}},
                        "stated": {},
                    }
                ]
            }
        )


class DemoModels(RecordingModels):
    """Model factory for the offline demo: every model the wiring asks for is the scripted binder.

    ``RecordingModels`` is Polisys's own dry-run factory (it records what was asked for and raises if called). We only
    override ``json_model`` - the one factory method the ledger uses.
    """

    def __init__(self) -> None:
        super().__init__()
        self.binder = ScriptedBinder()

    def json_model(self, *args: Any, **kwargs: Any) -> Callable[[str, str], str]:
        self.made.append({"kind": "json", "args": list(args), "scripted": True})
        return self.binder


def models_for_run() -> Tuple[Any, str]:
    """Return ``(models, label)``. A real model factory when ``POLISYS_BINDING_MODEL`` is set, else the scripted binder."""
    if os.environ.get("POLISYS_BINDING_MODEL"):
        from polisys.runtime.models import Models

        return Models(), f"real model {os.environ['POLISYS_BINDING_MODEL']}"
    return DemoModels(), "scripted binder (offline)"


# -- the single entry point ---------------------------------------------------------------------------------------------
def build_arm(
    profile: str,
    *,
    task_id: str,
    request: str,
    out_dir: Path | str | None = None,
    package: Optional[PolicyPackage] = None,
) -> Any:
    """Build the Polisys runtime (``parts``) of one profile for one task.

    ``parts.hooks`` is what a host hands to its hook registry. ``parts.audit`` is the audit log of every decision.
    """
    cfg = load_profile(profile)
    pkg = None if profile == "baseline" else (package or load_policy_package())
    if profile == "full" and os.environ.get("POLISYS_BINDING_MODEL"):
        cfg.obligations.model = os.environ["POLISYS_BINDING_MODEL"]
    ctx = RunContext(
        task_id=task_id,
        tool_specs=load_tool_specs(),
        request=request if cfg.sources.request else "",
        out_dir=Path(out_dir) if out_dir else None,
        message_tool="",
        host_features=HookRegistry.FEATURES,
    )
    models, _ = models_for_run()
    parts = build_runtime(cfg, pkg, ctx, models=models)
    parts.demo_models = models  # kept so the caller can show the scripted binder was used
    return parts
