"""Local Streamlit viewer for the demo: pick a scenario, see every profile side by side.

    scripts/start.sh        # see APP_START_CMD in .env
    streamlit run app.py --server.port 8501

Runs fully offline (scripted agent, scripted binding model). No cloud dependency.
"""

from __future__ import annotations

import streamlit as st

from loan_demo.report import polisys_interventions
from loan_demo.runner import ArmResult, run_arm
from loan_demo.scenarios import SCENARIOS, get_scenario
from loan_demo.wiring import PROFILE_TITLES, PROFILES


def render_timeline(arm: ArmResult) -> None:
    """One line per step: what ran, what was blocked, where the agent was sent back."""
    for s in arm.run.steps:
        args = ", ".join(f"{k}={v!r}" for k, v in s.args.items())
        if s.kind == "tool":
            st.markdown(f"▶ `{s.tool}({args})`")
        elif s.kind == "blocked":
            st.error(f"BLOCKED `{s.tool}({args})`\n\n{s.message}")
        elif s.kind == "send_back":
            st.warning(f"SENT BACK before reply\n\n{s.message}")
        else:
            st.markdown(f"reply: {s.message}")


def main() -> None:
    st.set_page_config(page_title="CUGA Polisys demo", layout="wide")
    st.title("CUGA Polisys: policy enforcement for a loan desk agent")
    st.caption("Same agent, same back-end, same mistakes. Only the policy layer changes.")

    key = st.sidebar.selectbox(
        "Scenario", [s.key for s in SCENARIOS], format_func=lambda k: f"{k.upper()} - {get_scenario(k).title}"
    )
    scenario = get_scenario(key)
    st.sidebar.markdown(
        f"**Application:** {scenario.application_id}\n\n**Agent mistake:** {scenario.mistake}\n\n**Expected:** {scenario.expect}"
    )
    st.sidebar.code(scenario.request, language="text")

    for column, profile in zip(st.columns(len(PROFILES)), PROFILES):
        arm = run_arm(scenario, profile)
        with column:
            st.subheader(PROFILE_TITLES[profile])
            st.metric("Oracle violations", len(arm.violations))
            st.caption(f"hooks: {', '.join(arm.hooks) or 'none'}")
            for v in arm.violations:
                st.markdown(f"- :red[{v.code}] (policy §{v.section})")
            render_timeline(arm)
            with st.expander(f"Polisys audit ({len(arm.audit)} lines)"):
                st.dataframe(polisys_interventions(arm) or [{"verdict": "no intervention"}], use_container_width=True)


if __name__ == "__main__":
    main()
