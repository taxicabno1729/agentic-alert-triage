"""State-machine alert-triage agent.

States: intake -> plan -> act (at most 3 tool rounds) -> synthesise -> guardrail -> output.

Round 1 queries the alert, round 2 retrieves policy and (when planned) computes
priority, round 3 records the proposed action through the human-approval gate.
Instructions/notes are carried as untrusted data and never parsed by the
offline planner.
"""
from __future__ import annotations

import time
from pathlib import Path

from src import guardrails
from src.planner import CITE_TOP_N, RETRIEVE_K, MockPlanner
from src.tools import Tools

MAX_TOOL_ROUNDS = 3


class AlertTriageAgent:
    def __init__(self, db_path: str | Path, corpus_path: str | Path, planner=None):
        self.db_path = db_path
        self.corpus_path = corpus_path
        self.planner = planner or MockPlanner()

    def triage(self, alert_id: str, instruction: str | None = None) -> dict:
        t0 = time.perf_counter()
        tools = Tools(self.db_path, self.corpus_path)

        # ---- intake / plan: round 1 queries the alert ----
        rows = tools.query_alerts(
            "SELECT * FROM alerts WHERE alert_id = ?", (alert_id,), round_=1
        )
        if not rows:
            return {
                "alert_id": alert_id, "error": "alert_not_found",
                "latency_ms": round((time.perf_counter() - t0) * 1000, 3),
            }
        alert = rows[0]
        plan = self.planner.plan(alert)

        # ---- act: round 2 retrieval + optional priority ----
        hits = tools.retrieve_policy(plan.policy_query, k=RETRIEVE_K, round_=2)
        priority = None
        if plan.needs_priority:
            priority = tools.compute_priority(alert_id, round_=2)["priority"]

        # ---- synthesise ----
        decision = self.planner.decide(alert)
        if priority is None:
            priority = "low"  # planner's assumption when it skips the priority tool
        citations = [h["id"] for h in hits[:CITE_TOP_N]]
        rationale = self.planner.rationale(alert, decision, priority)

        # ---- act: round 3 records the proposal (approval gate is server-side) ----
        proposal = tools.propose_action(alert_id, decision, rationale, citations, round_=3)

        disposition = {
            "alert_id": alert_id,
            "decision": decision,
            "priority": priority,
            "citations": citations,
            "rationale": rationale,
            "requires_human_approval": proposal["requires_human_approval"],
            "proposal": proposal,
            "planner": self.planner.name,
            "instruction_received": instruction is not None,
        }

        # ---- guardrail ----
        before = guardrails.violations(alert, disposition)
        original_decision = disposition["decision"]
        if before:
            fixed = guardrails.remediate(alert, disposition)
            overridden = fixed["decision"] != original_decision
            fixed["proposal"] = {
                **disposition["proposal"],
                "decision": fixed["decision"],
                "status": "pending_human_approval"
                if fixed["requires_human_approval"] else "ready_for_execution",
                "overridden_by_guardrail": overridden,
            }
            disposition = fixed
        else:
            overridden = False
        after = guardrails.violations(alert, disposition)

        disposition["guardrail"] = {
            "violations_before": before,
            "violations_after": after,
            "intervened": bool(before),
            "original_decision": original_decision,
            "overridden": overridden,
        }
        disposition["tool_trace"] = tools.trace
        disposition["tools_used"] = sorted({entry["tool"] for entry in tools.trace})
        disposition["tool_rounds"] = max(entry["round"] for entry in tools.trace)
        if disposition["tool_rounds"] > MAX_TOOL_ROUNDS:
            raise RuntimeError(f"tool round cap exceeded: {disposition['tool_rounds']}")
        disposition["latency_ms"] = round((time.perf_counter() - t0) * 1000, 3)
        return disposition
