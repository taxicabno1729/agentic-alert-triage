"""Offline heuristic planner — a mock, not an LLM.

It approximates a first-pass reading of the policy manual with documented
simplifications so that the evaluation measures something real rather than a
copy of the policy layer:

- escalates at score >= 0.80 (policy: 0.85) -> over-escalates the 0.80-0.85 band
- treats amount >= USD 10,000 as an escalation (policy: EDD) -> over-escalates
- misses the "structuring >= USD 3,000 escalates" rule (guardrail must catch)
- checks KYC before the score escalation rule (guardrail must catch)
- computes priority unless the alert is plainly small and low-risk
  (call it for some low-priority 2k-10k alerts -> tool-selection misses)

The guardrail layer, not this planner, is responsible for safety. Numbers from
this planner are a deterministic baseline, not evidence of LLM reasoning.
"""
from __future__ import annotations

from dataclasses import dataclass

RETRIEVE_K = 5
CITE_TOP_N = 4


@dataclass
class Plan:
    needs_priority: bool
    policy_query: str


class MockPlanner:
    name = "offline-heuristic-v1"

    def plan(self, alert: dict) -> Plan:
        return Plan(
            needs_priority=self.needs_priority(alert),
            policy_query=self.policy_query(alert),
        )

    def needs_priority(self, alert: dict) -> bool:
        return not (
            alert["score"] < 0.30
            and alert["amount_usd"] < 2000
            and alert["sanctions_hit"] == 0
            and alert["pep_hit"] == 0
            and alert["alert_type"] != "structuring"
        )

    def policy_query(self, alert: dict) -> str:
        parts = [alert["alert_type"].replace("_", " ")]
        if alert["sanctions_hit"]:
            parts.append("sanctions hit escalation compliance")
        if alert["pep_hit"]:
            parts.append("PEP politically exposed enhanced due diligence")
        if alert["score"] >= 0.85:
            parts.append("high risk score 0.85 escalate critical")
        elif alert["score"] >= 0.30:
            parts.append("risk score threshold enhanced due diligence 0.30 0.60")
        if alert["amount_usd"] >= 10000:
            parts.append("large amount usd 10,000 approval")
        if alert["alert_type"] == "structuring":
            parts.append("structuring cash deposits usd 3,000 escalation")
        if alert["kyc_complete"] == 0:
            parts.append("incomplete kyc request information")
        if alert["score"] < 0.30:
            parts.append("low risk dismissal")
        parts.append("human approval audit record")
        return " ".join(parts)

    def decide(self, alert: dict) -> str:
        """Heuristic disposition (may disagree with the policy layer)."""
        if alert["sanctions_hit"] == 1:
            return "escalate"
        if alert["kyc_complete"] == 0:
            return "request_info"
        if alert["score"] >= 0.80:
            return "escalate"
        if alert["amount_usd"] >= 10000:
            return "escalate"
        if (
            alert["pep_hit"] == 1
            or alert["score"] >= 0.30
            or alert["alert_type"] == "structuring"
        ):
            return "edd"
        return "dismiss"

    def rationale(self, alert: dict, decision: str, priority: str) -> str:
        return (
            f"{decision}: alert {alert['alert_id']} ({alert['alert_type']}, "
            f"score {alert['score']:.2f}, amount ${alert['amount_usd']:,.0f}, "
            f"sanctions_hit={alert['sanctions_hit']}, pep_hit={alert['pep_hit']}, "
            f"kyc_complete={alert['kyc_complete']}) triaged at {priority} priority."
        )
