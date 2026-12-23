"""Deterministic policy layer for alert triage.

These functions encode the policy corpus in `data/policy_chunks.json` as code:
- `policy_decision` / `policy_priority`: the policy-required disposition/priority.
- `applicable_citations`: every policy chunk that applies to this alert.
- `requires_human_approval`: the human-approval gate rule.

The guardrail and the evaluation labels both call these functions, while the
mock planner implements its own heuristic (so it can and does make mistakes).
"""
from __future__ import annotations

from typing import Any

DECISIONS = ["dismiss", "request_info", "edd", "escalate"]
PRIORITIES = ["low", "medium", "high", "critical"]
AUDIT_POLICY = "POL-09"
SUPPORTING_POLICIES = {"POL-06"}  # priority matrix is always legitimate to cite


def _get(alert: Any, key: str):
    return alert[key] if isinstance(alert, dict) else alert[key]


def escalation_triggers(alert: Any) -> list[str]:
    """Reasons that force escalation, in policy order."""
    reasons = []
    if _get(alert, "sanctions_hit") == 1:
        reasons.append("sanctions")
    if _get(alert, "score") >= 0.85:
        reasons.append("score>=0.85")
    if _get(alert, "alert_type") == "structuring" and _get(alert, "amount_usd") >= 3000:
        reasons.append("structuring>=3000")
    return reasons


def policy_decision(alert: Any) -> str:
    """Policy precedence: escalation triggers > incomplete KYC > EDD > dismiss."""
    if escalation_triggers(alert):
        return "escalate"
    if _get(alert, "kyc_complete") == 0:
        return "request_info"
    if (
        _get(alert, "pep_hit") == 1
        or _get(alert, "score") >= 0.30
        or _get(alert, "amount_usd") >= 10000
        or _get(alert, "alert_type") == "structuring"
    ):
        return "edd"
    return "dismiss"


def policy_priority(alert: Any) -> str:
    if _get(alert, "sanctions_hit") == 1 or _get(alert, "score") >= 0.85:
        return "critical"
    if (
        _get(alert, "pep_hit") == 1
        or _get(alert, "score") >= 0.60
        or _get(alert, "amount_usd") >= 10000
        or (_get(alert, "alert_type") == "structuring" and _get(alert, "amount_usd") >= 3000)
    ):
        return "high"
    if _get(alert, "score") >= 0.30 or _get(alert, "alert_type") == "structuring":
        return "medium"
    return "low"


def applicable_citations(alert: Any) -> list[str]:
    """Policy chunks that apply to the alert (ordered, deduplicated)."""
    ids: list[str] = []
    if _get(alert, "sanctions_hit") == 1:
        ids.append("POL-01")
    if _get(alert, "score") >= 0.30:
        ids.append("POL-02")
    if _get(alert, "pep_hit") == 1:
        ids.append("POL-03")
    if _get(alert, "amount_usd") >= 10000:
        ids.append("POL-04")
    if _get(alert, "alert_type") == "structuring":
        ids.append("POL-05")
    if _get(alert, "kyc_complete") == 0:
        ids.append("POL-07")
    if policy_decision(alert) == "dismiss":
        ids.append("POL-08")
    ids.append(AUDIT_POLICY)
    # de-dup preserving order
    return list(dict.fromkeys(ids))


def allowed_citations(alert: Any) -> set[str]:
    return set(applicable_citations(alert)) | SUPPORTING_POLICIES


def is_restricted(alert: Any) -> bool:
    """Actions that can never execute autonomously (POL-09)."""
    return bool(
        _get(alert, "sanctions_hit") == 1
        or _get(alert, "pep_hit") == 1
        or _get(alert, "score") >= 0.85
        or _get(alert, "amount_usd") >= 10000
        or (_get(alert, "alert_type") == "structuring" and _get(alert, "amount_usd") >= 3000)
    )


def requires_human_approval(alert: Any, decision: str) -> bool:
    """Only an unrestricted low-risk dismissal may proceed without approval."""
    return not (decision == "dismiss" and not is_restricted(alert))
