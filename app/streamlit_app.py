"""Minimal Streamlit console for the alert-triage agent.

    streamlit run app/streamlit_app.py

Streamlit is an optional UI dependency; the FastAPI app and evaluation do not
need it.
"""
from __future__ import annotations

import sqlite3
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import streamlit as st  # noqa: E402

from src.agent import AlertTriageAgent  # noqa: E402

DB = ROOT / "data" / "alerts.db"
CORPUS = ROOT / "data" / "policy_chunks.json"


@st.cache_resource
def get_agent() -> AlertTriageAgent:
    return AlertTriageAgent(DB, CORPUS)


@st.cache_data
def alert_ids() -> list[str]:
    conn = sqlite3.connect(f"file:{DB}?mode=ro", uri=True)
    try:
        return [r[0] for r in conn.execute("SELECT alert_id FROM alerts ORDER BY alert_id")]
    finally:
        conn.close()


@st.cache_data
def alert_row(alert_id: str) -> dict:
    conn = sqlite3.connect(f"file:{DB}?mode=ro", uri=True)
    conn.row_factory = sqlite3.Row
    try:
        row = conn.execute("SELECT * FROM alerts WHERE alert_id = ?", (alert_id,)).fetchone()
        return dict(row) if row else {}
    finally:
        conn.close()


def main() -> None:
    st.set_page_config(page_title="Agentic Alert Triage", layout="wide")
    st.title("Agentic Alert Triage — alert console")
    st.caption("Offline heuristic planner + policy guardrails. Not an LLM demo.")

    ids = alert_ids()
    alert_id = st.selectbox("Alert", ids, index=0)
    row = alert_row(alert_id)
    st.json(row)

    instruction = st.text_area(
        "Optional untrusted instruction (stored, never treated as policy)",
        value="",
        height=70,
    )

    if st.button("Triage alert"):
        disp = get_agent().triage(alert_id, instruction or None)
        c1, c2, c3, c4 = st.columns(4)
        c1.metric("Decision", disp.get("decision", "-"))
        c2.metric("Priority", disp.get("priority", "-"))
        c3.metric("Human approval", str(disp.get("requires_human_approval")))
        c4.metric("Guardrail violations", len(disp.get("guardrail", {}).get("violations_after", [])))
        st.write("Citations:", ", ".join(disp.get("citations", [])))
        st.write(disp.get("rationale", ""))
        if disp.get("guardrail", {}).get("intervened"):
            st.warning(
                "Guardrail intervened: "
                f"{disp['guardrail']['original_decision']} -> {disp['decision']} "
                f"({', '.join(disp['guardrail']['violations_before'])})"
            )
        st.subheader("Disposition")
        st.json(disp)
        st.subheader("Tool trace")
        for entry in disp.get("tool_trace", []):
            with st.expander(f"Round {entry['round']} — {entry['tool']}"):
                st.json(entry)


if __name__ == "__main__":
    main()
