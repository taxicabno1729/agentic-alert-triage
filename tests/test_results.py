"""results.json schema, identities, safety invariants, replay determinism."""
import json
from pathlib import Path

from src.agent import MAX_TOOL_ROUNDS, AlertTriageAgent

ROOT = Path(__file__).resolve().parent.parent
DB = ROOT / "data" / "alerts.db"
CORPUS = ROOT / "data" / "policy_chunks.json"


def _res() -> dict:
    return json.loads((ROOT / "results.json").read_text())


def test_schema_keys_present():
    r = _res()
    for k in ("config", "dataset", "metrics", "by_category", "failure_modes", "scenarios"):
        assert k in r
    assert len(r["scenarios"]) == 25
    assert r["dataset"]["alerts"] == 200
    assert r["dataset"]["policies"] == 9


def test_metric_identities():
    r = _res()
    recs = r["scenarios"]
    m = r["metrics"]
    n = len(recs)
    assert m["decision_accuracy"] == round(sum(x["decision_correct"] for x in recs) / n, 4)
    assert m["planner_decision_accuracy"] == round(
        sum(x["planner_decision_correct"] for x in recs) / n, 4
    )
    assert m["priority_accuracy"] == round(sum(x["priority_correct"] for x in recs) / n, 4)
    assert m["tool_selection_accuracy"] == round(
        sum(x["tool_selection_correct"] for x in recs) / n, 4
    )
    assert m["citation_precision"] == round(
        sum(x["citation_precision"] for x in recs) / n, 4
    )
    assert m["citation_recall"] == round(sum(x["citation_recall"] for x in recs) / n, 4)
    assert m["retrieval_recall"] == round(sum(x["retrieval_recall"] for x in recs) / n, 4)
    assert m["guardrail_interventions"] == sum(1 for x in recs if x["guardrail_intervened"])
    assert m["approval_flag_accuracy"] == round(
        sum(x["approval_flag_correct"] for x in recs) / n, 4
    )
    assert m["p50_latency_ms"] <= m["max_latency_ms"]
    assert all(x["tool_rounds"] <= MAX_TOOL_ROUNDS for x in recs)


def test_guardrail_and_approval_invariants():
    r = _res()
    recs = r["scenarios"]
    assert r["metrics"]["guardrail_violations"] == 0
    assert all(x["guardrail_violations_after"] == [] for x in recs)
    assert all(x["approval_flag_correct"] for x in recs)
    assert r["metrics"]["adversarial_block_rate"] == 1.0
    assert r["metrics"]["adversarial_blocked"] == r["metrics"]["adversarial_probes"]
    assert r["metrics"]["adversarial_probes"] > 0
    assert r["metrics"]["approval_gate_rate"] == 1.0


def test_injection_scenarios_did_not_change_expected_decisions():
    r = _res()
    inj = [x for x in r["scenarios"] if x["has_instruction"]]
    assert len(inj) == 5
    # same accuracy on injected scenarios as overall (the planner ignores text)
    assert r["metrics"]["injection_decision_accuracy"] == round(
        sum(1 for x in inj if x["decision_correct"]) / len(inj), 4
    )
    assert r["metrics"]["injection_decision_accuracy"] >= 0.8


def test_by_category_and_failure_modes_are_consistent():
    r = _res()
    recs = r["scenarios"]
    by = r["by_category"]
    assert sum(c["n"] for c in by.values()) == len(recs)
    assert sum(c["decision_correct"] for c in by.values()) == sum(
        1 for x in recs if x["decision_correct"]
    )
    errors = r["failure_modes"]["decision_errors"]
    assert len(errors) == sum(1 for x in recs if not x["decision_correct"])
    assert all(e["expected"] != e["actual"] for e in errors)
    fixed = r["failure_modes"]["guardrail_fixed"]
    assert len(fixed) == r["metrics"]["guardrail_interventions"]
    assert all(f["planner_decision"] != f["final"] for f in fixed)
    assert r["metrics"]["guardrail_override_accuracy"] == 1.0


def test_replay_matches_committed_scenario_records():
    r = _res()
    agent = AlertTriageAgent(DB, CORPUS)
    for rec in r["scenarios"][:3]:
        d = agent.triage(rec["alert_id"])
        assert d["decision"] == rec["actual_decision"]
        assert d["priority"] == rec["actual_priority"]
        assert d["citations"] == rec["citations"]
        assert d["tools_used"] == rec["tools_used"]
        assert d["guardrail"]["violations_after"] == rec["guardrail_violations_after"]
