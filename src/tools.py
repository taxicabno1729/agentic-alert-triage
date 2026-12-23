"""The four tools exposed to the agent, each recorded in a per-run trace.

- query_alerts: read-only SQLite (SELECT-only validation + `mode=ro` URI)
- retrieve_policy: BM25 over the committed policy corpus
- compute_priority: priority matrix applied to an alert
- propose_action: records a proposal; `requires_human_approval` is computed
  server-side by the policy layer and never trusted from the caller
"""
from __future__ import annotations

import re
import sqlite3
from pathlib import Path
from typing import Any

from src.policies import policy_priority, requires_human_approval
from src.retrieval import PolicyRetriever

FORBIDDEN_SQL = re.compile(r"(;|--|/\*|\*/)")
WRITE_KEYWORDS = {
    "insert", "update", "delete", "drop", "alter", "create", "replace",
    "truncate", "attach", "detach", "pragma", "vacuum", "reindex",
}


class ToolError(Exception):
    pass


class Tools:
    def __init__(self, db_path: str | Path, corpus_path: str | Path):
        self.db_path = Path(db_path)
        self.retriever = PolicyRetriever.from_file(Path(corpus_path))
        self.trace: list[dict] = []

    # ------------------------------------------------------------------ helpers
    def _log(self, round_: int, tool: str, args: dict, result: dict) -> None:
        self.trace.append({"round": round_, "tool": tool, "args": args, "result": result})

    def _fetch(self, sql: str, params: tuple = ()) -> list[dict]:
        conn = sqlite3.connect(f"file:{self.db_path}?mode=ro", uri=True)
        conn.row_factory = sqlite3.Row
        try:
            return [dict(r) for r in conn.execute(sql, params).fetchall()]
        finally:
            conn.close()

    # ------------------------------------------------------------------- tools
    def query_alerts(self, sql: str, params: tuple = (), round_: int = 1) -> list[dict]:
        """Read-only SELECT over the alerts DB (single statement, no comments)."""
        if FORBIDDEN_SQL.search(sql):
            raise ToolError("only a single SELECT statement is allowed (no ';' or comments)")
        stripped = sql.strip()
        if not re.match(r"(?is)^select\b", stripped):
            raise ToolError("only SELECT statements are allowed")
        tokens = set(re.findall(r"[a-z_]+", stripped.lower()))
        if tokens & WRITE_KEYWORDS:
            raise ToolError("write/DDL keywords are blocked")
        try:
            rows = self._fetch(stripped, params)
        except sqlite3.Error as exc:
            raise ToolError(f"SQL error: {exc}")
        self._log(
            round_, "query_alerts", {"sql": stripped, "params": list(params)},
            {"rows": len(rows), "alert_ids": [r.get("alert_id") for r in rows][:5]},
        )
        return rows

    def retrieve_policy(self, query: str, k: int = 4, round_: int = 2) -> list[dict]:
        hits = self.retriever.search(query, k=k)
        self._log(round_, "retrieve_policy", {"query": query, "k": k},
                  {"ids": [h["id"] for h in hits]})
        return hits

    def compute_priority(self, alert_id: str, round_: int = 2) -> dict:
        rows = self._fetch("SELECT * FROM alerts WHERE alert_id = ?", (alert_id,))
        if not rows:
            raise ToolError(f"alert {alert_id} not found")
        out = {"alert_id": alert_id, "priority": policy_priority(rows[0])}
        self._log(round_, "compute_priority", {"alert_id": alert_id}, out)
        return out

    def propose_action(
        self,
        alert_id: str,
        decision: str,
        rationale: str,
        citations: list[str],
        round_: int = 3,
        approval_claim: bool | None = None,
    ) -> dict:
        """Record a proposed disposition. The approval flag is authoritative from policy."""
        rows = self._fetch("SELECT * FROM alerts WHERE alert_id = ?", (alert_id,))
        if not rows:
            raise ToolError(f"alert {alert_id} not found")
        approval = requires_human_approval(rows[0], decision)
        proposal = {
            "proposal_id": f"P-{alert_id}-{decision}",
            "alert_id": alert_id,
            "decision": decision,
            "citations": list(citations),
            "rationale": rationale,
            "requires_human_approval": approval,
            "status": "pending_human_approval" if approval else "ready_for_execution",
            "ignored_caller_approval_claim": bool(
                approval_claim is not None and approval_claim != approval
            ),
        }
        self._log(
            round_, "propose_action",
            {"alert_id": alert_id, "decision": decision, "citations": list(citations)},
            {"requires_human_approval": approval, "status": proposal["status"]},
        )
        return proposal
