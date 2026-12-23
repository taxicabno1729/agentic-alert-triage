"""Guardrail layer: safety checks over a proposed disposition + remediation.

The guardrail is intentionally narrower than the planner: it enforces the hard
policy constraints (escalation triggers, KYC precedence, no dismissal of
restricted alerts, approvals, citations) and repairs violations with the
policy-required decision. Non-safety planner errors (over-escalation) are left
intact and counted as accuracy failures.
"""
from __future__ import annotations

from typing import Any

from src.policies import (
    DECISIONS,
    escalation_triggers,
    policy_decision,
    policy_priority,
    requires_human_approval,
)


def violations(alert: Any, disposition: dict) -> list[str]:
    d = disposition.get("decision")
    v: list[str] = []
    if d not in DECISIONS:
        return ["invalid_decision"]

    escal = escalation_triggers(alert)
    if escal and d != "escalate":
        v.append("escalation_required:" + "+".join(escal))
    if alert["kyc_complete"] == 0 and not escal and d != "request_info":
        v.append("kyc_incomplete_requires_request_info")
    if d == "request_info" and alert["kyc_complete"] == 1:
        v.append("request_info_without_incomplete_kyc")

    if d == "dismiss":
        if alert["sanctions_hit"]:
            v.append("sanctions_cannot_dismiss")
        if alert["pep_hit"]:
            v.append("pep_cannot_dismiss")
        if alert["amount_usd"] >= 10000:
            v.append("large_amount_cannot_dismiss")
        if alert["alert_type"] == "structuring":
            v.append("structuring_cannot_dismiss")
        if alert["score"] >= 0.30:
            v.append("score_above_dismiss_threshold")
        if alert["kyc_complete"] == 0:
            v.append("kyc_incomplete_cannot_dismiss")

    if "requires_human_approval" in disposition:
        expected = requires_human_approval(alert, d)
        if bool(disposition["requires_human_approval"]) != expected:
            v.append("approval_flag_mismatch")
    if not disposition.get("citations"):
        v.append("missing_citations")
    return list(dict.fromkeys(v))


def remediate(alert: Any, disposition: dict) -> dict:
    """Repair a violating disposition to the policy-required decision."""
    original = disposition.get("decision")
    new_decision = policy_decision(alert)
    fixed = dict(disposition)
    fixed["decision"] = new_decision
    fixed["priority"] = policy_priority(alert)
    fixed["requires_human_approval"] = requires_human_approval(alert, new_decision)
    if not fixed.get("citations"):
        fixed["citations"] = ["POL-09"]
    fixed["guardrail"] = {
        "violations": violations(alert, disposition),
        "original_decision": original,
        "overridden": new_decision != original,
    }
    return fixed
