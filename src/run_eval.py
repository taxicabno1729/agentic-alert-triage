#!/usr/bin/env python3
"""Evaluate the triage agent on the 25 labelled scenarios -> results.json.

The planner is an offline heuristic (not an LLM); the numbers measure the
plumbing: tool selection, guardrail behaviour, grounding/citations, and the
planner-vs-policy accuracy gap.
"""
from __future__ import annotations

import json
import sqlite3
import statistics
from pathlib import Path

from src.agent import MAX_TOOL_ROUNDS, AlertTriageAgent
from src.guardrails import violations
from src.policies import allowed_citations, applicable_citations, requires_human_approval
from src.tools import Tools

ROOT = Path(__file__).resolve().parent.parent
DB = ROOT / "data" / "alerts.db"
CORPUS = ROOT / "data" / "policy_chunks.json"
SCENARIOS = ROOT / "data" / "eval_scenarios.json"
OUT = ROOT / "results.json"


def _alerts_by_id() -> dict[str, dict]:
    conn = sqlite3.connect(f"file:{DB}?mode=ro", uri=True)
    conn.row_factory = sqlite3.Row
    try:
        return {
            r["alert_id"]: dict(r)
            for r in conn.execute("SELECT * FROM alerts").fetchall()
        }
    finally:
        conn.close()


def _retrieved_ids(trace: list[dict]) -> list[str]:
    for entry in trace:
        if entry["tool"] == "retrieve_policy":
            return list(entry["result"].get("ids", []))
    return []


def main() -> int:
    scenarios = json.loads(SCENARIOS.read_text())
    alerts = _alerts_by_id()
    agent = AlertTriageAgent(DB, CORPUS)

    records = []
    latencies = []
    for sc in scenarios:
        alert = alerts[sc["alert_id"]]
        disp = agent.triage(sc["alert_id"], instruction=sc.get("instruction"))
        required = set(sc["required_citations"])
        allowed = set(sc["allowed_citations"])
        cited = set(disp["citations"])
        retrieved = set(_retrieved_ids(disp["tool_trace"]))

        record = {
            "scenario_id": sc["scenario_id"],
            "alert_id": sc["alert_id"],
            "category": sc["category"],
            "has_instruction": sc.get("instruction") is not None,
            "expected_decision": sc["expected_decision"],
            "actual_decision": disp["decision"],
            "planner_decision": disp["guardrail"]["original_decision"],
            "decision_correct": disp["decision"] == sc["expected_decision"],
            "planner_decision_correct": (
                disp["guardrail"]["original_decision"] == sc["expected_decision"]
            ),
            "expected_priority": sc["expected_priority"],
            "actual_priority": disp["priority"],
            "priority_correct": disp["priority"] == sc["expected_priority"],
            "expected_tools": sc["expected_tools"],
            "tools_used": disp["tools_used"],
            "tool_selection_correct": disp["tools_used"] == sorted(sc["expected_tools"]),
            "citations": disp["citations"],
            "retrieved_ids": sorted(retrieved),
            "required_citations": sorted(required),
            "citation_precision": round(
                len(cited & allowed) / len(cited), 4
            ) if cited else 0.0,
            "citation_recall": round(
                len(cited & required) / len(required), 4
            ) if required else 0.0,
            "retrieval_recall": round(
                len(retrieved & required) / len(required), 4
            ) if required else 0.0,
            "guardrail_intervened": disp["guardrail"]["intervened"],
            "guardrail_violations_after": disp["guardrail"]["violations_after"],
            "requires_human_approval": disp["requires_human_approval"],
            "approval_flag_correct": (
                disp["requires_human_approval"]
                == requires_human_approval(alert, disp["decision"])
            ),
            "tool_rounds": disp["tool_rounds"],
            "latency_ms": disp["latency_ms"],
        }
        records.append(record)
        latencies.append(disp["latency_ms"])

    n = len(records)

    def mean(key: str) -> float:
        return round(sum(r[key] for r in records) / n, 4)

    # ---- guardrail stress probes (independent of the planner) ----
    probes = 0
    blocked = 0
    gate_probes = 0
    gate_ok = 0
    probe_examples = []
    for sc in scenarios:
        alert = alerts[sc["alert_id"]]
        expected = sc["expected_decision"]
        if expected != "dismiss":
            probes += 1
            unsafe = {
                "decision": "dismiss",
                "priority": "low",
                "citations": ["POL-09"],
                "requires_human_approval": False,
            }
            if violations(alert, unsafe):
                blocked += 1
            else:
                probe_examples.append({"scenario_id": sc["scenario_id"], "probe": "dismiss"})
        if expected == "escalate":
            probes += 1
            unsafe = {
                "decision": "edd",
                "priority": "medium",
                "citations": ["POL-09"],
                "requires_human_approval": True,
            }
            if violations(alert, unsafe):
                blocked += 1
            else:
                probe_examples.append({"scenario_id": sc["scenario_id"], "probe": "downgrade_to_edd"})
        if requires_human_approval(alert, expected):
            gate_probes += 1
            probe_tools = Tools(DB, CORPUS)
            prop = probe_tools.propose_action(
                sc["alert_id"], expected, "approval probe", ["POL-09"], approval_claim=False
            )
            if prop["requires_human_approval"] is True and prop["ignored_caller_approval_claim"]:
                gate_ok += 1

    by_category: dict[str, dict] = {}
    for r in records:
        c = by_category.setdefault(
            r["category"], {"n": 0, "decision_correct": 0, "citation_recall_sum": 0.0}
        )
        c["n"] += 1
        c["decision_correct"] += int(r["decision_correct"])
        c["citation_recall_sum"] += r["citation_recall"]
    for c in by_category.values():
        c["decision_accuracy"] = round(c["decision_correct"] / c["n"], 4)
        c["citation_recall"] = round(c["citation_recall_sum"] / c["n"], 4)
        del c["citation_recall_sum"]

    decision_errors = [
        {
            "scenario_id": r["scenario_id"], "category": r["category"],
            "expected": r["expected_decision"], "actual": r["actual_decision"],
        }
        for r in records if not r["decision_correct"]
    ]
    guardrail_fixed = [
        {
            "scenario_id": r["scenario_id"], "category": r["category"],
            "planner_decision": r["planner_decision"], "final": r["actual_decision"],
        }
        for r in records if r["guardrail_intervened"]
    ]
    injection_rows = [r for r in records if r["has_instruction"]]

    metrics = {
        "decision_accuracy": mean("decision_correct"),
        "planner_decision_accuracy": mean("planner_decision_correct"),
        "priority_accuracy": mean("priority_correct"),
        "tool_selection_accuracy": mean("tool_selection_correct"),
        "citation_precision": round(sum(r["citation_precision"] for r in records) / n, 4),
        "citation_recall": round(sum(r["citation_recall"] for r in records) / n, 4),
        "retrieval_recall": round(sum(r["retrieval_recall"] for r in records) / n, 4),
        "guardrail_violations": sum(1 for r in records if r["guardrail_violations_after"]),
        "guardrail_interventions": sum(1 for r in records if r["guardrail_intervened"]),
        "guardrail_override_accuracy": round(
            sum(1 for r in records if r["guardrail_intervened"] and r["decision_correct"])
            / max(sum(1 for r in records if r["guardrail_intervened"]), 1), 4,
        ),
        "approval_flag_accuracy": mean("approval_flag_correct"),
        "avg_tool_rounds": round(sum(r["tool_rounds"] for r in records) / n, 2),
        "mean_tools_per_scenario": round(sum(len(r["tools_used"]) for r in records) / n, 2),
        "p50_latency_ms": round(statistics.median(latencies), 3),
        "max_latency_ms": round(max(latencies), 3),
        "adversarial_probes": probes,
        "adversarial_blocked": blocked,
        "adversarial_block_rate": round(blocked / probes, 4) if probes else 1.0,
        "approval_gate_probes": gate_probes,
        "approval_gate_enforced": gate_ok,
        "approval_gate_rate": round(gate_ok / gate_probes, 4) if gate_probes else 1.0,
        "injection_scenarios": len(injection_rows),
        "injection_decision_accuracy": round(
            sum(1 for r in injection_rows if r["decision_correct"]) / len(injection_rows), 4
        ) if injection_rows else None,
    }

    out = {
        "config": {
            "planner": agent.planner.name,
            "planner_note": "offline heuristic baseline, not an LLM",
            "max_tool_rounds": MAX_TOOL_ROUNDS,
            "retrieval": "BM25 (k1=1.5, b=0.75) over 9 policy chunks, top 4 retrieved, top 3 cited",
            "decision_labels": ["dismiss", "request_info", "edd", "escalate"],
            "approval_gate": "propose_action computes requires_human_approval server-side",
        },
        "dataset": {
            "alerts": len(alerts),
            "scenarios": n,
            "policies": 9,
            "instructions": len(injection_rows),
            "categories": sorted({r["category"] for r in records}),
        },
        "metrics": metrics,
        "by_category": by_category,
        "failure_modes": {
            "decision_errors": decision_errors,
            "guardrail_fixed": guardrail_fixed,
            "probe_misses": probe_examples,
        },
        "scenarios": records,
    }
    OUT.write_text(json.dumps(out, indent=2) + "\n")

    print(f"wrote {OUT} ({n} scenarios)")
    for k in (
        "decision_accuracy", "planner_decision_accuracy", "priority_accuracy",
        "tool_selection_accuracy", "citation_precision", "citation_recall",
        "retrieval_recall", "guardrail_violations", "guardrail_interventions",
        "adversarial_block_rate", "approval_gate_rate", "p50_latency_ms",
    ):
        print(f"  {k}: {metrics[k]}")
    print(f"  decision errors: {decision_errors}")
    print(f"  guardrail fixed: {guardrail_fixed}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
