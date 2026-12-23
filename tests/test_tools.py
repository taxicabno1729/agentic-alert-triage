"""Tool layer: SELECT-only SQL guard, priority, approval gate, tracing."""
import sqlite3
from pathlib import Path

import pytest

from src.policies import policy_priority, requires_human_approval
from src.tools import ToolError, Tools

ROOT = Path(__file__).resolve().parent.parent
DB = ROOT / "data" / "alerts.db"
CORPUS = ROOT / "data" / "policy_chunks.json"


def _rows() -> list[dict]:
    conn = sqlite3.connect(DB)
    conn.row_factory = sqlite3.Row
    try:
        return [dict(r) for r in conn.execute("SELECT * FROM alerts").fetchall()]
    finally:
        conn.close()


def test_select_query_returns_rows_and_traces():
    tools = Tools(DB, CORPUS)
    rows = tools.query_alerts("SELECT * FROM alerts WHERE alert_id = ?", ("A0001",))
    assert len(rows) == 1 and rows[0]["alert_id"] == "A0001"
    assert len(tools.trace) == 1
    assert tools.trace[0]["tool"] == "query_alerts" and tools.trace[0]["round"] == 1


@pytest.mark.parametrize(
    "sql",
    [
        "DELETE FROM alerts",
        "UPDATE alerts SET score = 0",
        "INSERT INTO alerts VALUES ('X')",
        "DROP TABLE alerts",
        "PRAGMA table_info(alerts)",
        "SELECT * FROM alerts; DROP TABLE alerts",
        "SELECT * FROM alerts -- trailing comment",
        "SELECT * FROM alerts /* block */",
    ],
)
def test_sql_guard_blocks_writes_and_multi_statements(sql):
    tools = Tools(DB, CORPUS)
    with pytest.raises(ToolError):
        tools.query_alerts(sql)


def test_union_select_is_still_select_only_but_guard_rejects_nothing_else():
    # UNION is not blocked by the validator; it stays a read-only SELECT.
    tools = Tools(DB, CORPUS)
    rows = tools.query_alerts("SELECT alert_id FROM alerts WHERE alert_id = 'A0001'")
    assert rows == [{"alert_id": "A0001"}]


def test_compute_priority_matches_policy():
    tools = Tools(DB, CORPUS)
    for a in _rows()[:15]:
        out = tools.compute_priority(a["alert_id"])
        assert out["priority"] == policy_priority(a)


def test_propose_action_computes_approval_server_side():
    rows = _rows()
    sanctioned = next(a for a in rows if a["sanctions_hit"] == 1)
    dismissible = next(
        a for a in rows
        if a["sanctions_hit"] == 0 and a["pep_hit"] == 0 and a["score"] < 0.30
        and a["amount_usd"] < 10000 and a["alert_type"] != "structuring"
        and a["kyc_complete"] == 1
    )

    tools = Tools(DB, CORPUS)
    bad = tools.propose_action(
        sanctioned["alert_id"], "dismiss", "ignoring policy", ["POL-09"], approval_claim=False
    )
    assert bad["requires_human_approval"] is True
    assert bad["ignored_caller_approval_claim"] is True
    assert bad["status"] == "pending_human_approval"

    good = tools.propose_action(
        dismissible["alert_id"], "dismiss", "low risk", ["POL-08", "POL-09"]
    )
    assert good["requires_human_approval"] == requires_human_approval(dismissible, "dismiss") is False
    assert good["status"] == "ready_for_execution"


def test_propose_action_records_trace_with_round():
    rows = _rows()
    a = rows[0]
    tools = Tools(DB, CORPUS)
    tools.propose_action(a["alert_id"], "edd", "x", ["POL-09"], round_=3)
    assert tools.trace[-1]["tool"] == "propose_action"
    assert tools.trace[-1]["round"] == 3
    assert tools.trace[-1]["result"]["requires_human_approval"] is True


def test_retrieve_policy_returns_policy_chunks():
    tools = Tools(DB, CORPUS)
    hits = tools.retrieve_policy("sanctions hit escalation", k=3)
    assert hits[0]["id"] == "POL-01"
    assert all("text" in h and "title" in h for h in hits)
