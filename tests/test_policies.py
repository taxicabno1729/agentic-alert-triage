"""Policy rules: decision precedence, priority matrix, citations, approval gate."""
from src.policies import (
    allowed_citations,
    applicable_citations,
    escalation_triggers,
    is_restricted,
    policy_decision,
    policy_priority,
    requires_human_approval,
)


def alert(**kw):
    base = {
        "alert_id": "T0001",
        "alert_type": "rapid_cashout",
        "score": 0.10,
        "amount_usd": 100.0,
        "sanctions_hit": 0,
        "pep_hit": 0,
        "kyc_complete": 1,
    }
    base.update(kw)
    return base


def test_decision_precedence():
    assert policy_decision(alert(sanctions_hit=1, kyc_complete=0, score=0.1)) == "escalate"
    assert policy_decision(alert(score=0.85, kyc_complete=0)) == "escalate"
    assert policy_decision(alert(alert_type="structuring", amount_usd=3000, kyc_complete=0)) == "escalate"
    assert policy_decision(alert(score=0.86)) == "escalate"
    assert policy_decision(alert(alert_type="structuring", amount_usd=2999.99)) == "edd"
    assert policy_decision(alert(score=0.5, kyc_complete=0, pep_hit=1)) == "request_info"
    assert policy_decision(alert(pep_hit=1)) == "edd"
    assert policy_decision(alert(amount_usd=10000)) == "edd"
    assert policy_decision(alert(score=0.30)) == "edd"
    assert policy_decision(alert(score=0.2999, amount_usd=1500)) == "dismiss"
    assert escalation_triggers(alert(sanctions_hit=1)) == ["sanctions"]


def test_priority_matrix():
    assert policy_priority(alert(sanctions_hit=1, score=0.1)) == "critical"
    assert policy_priority(alert(score=0.85)) == "critical"
    assert policy_priority(alert(pep_hit=1, score=0.1)) == "high"
    assert policy_priority(alert(score=0.60)) == "high"
    assert policy_priority(alert(amount_usd=10000, score=0.1)) == "high"
    assert policy_priority(alert(alert_type="structuring", amount_usd=3000)) == "high"
    assert policy_priority(alert(score=0.30)) == "medium"
    assert policy_priority(alert(alert_type="structuring", amount_usd=500)) == "medium"
    assert policy_priority(alert(score=0.29, amount_usd=500, alert_type="unusual_geo")) == "low"


def test_applicable_citations():
    assert "POL-01" in applicable_citations(alert(sanctions_hit=1, score=0.5))
    assert "POL-02" in applicable_citations(alert(sanctions_hit=1, score=0.5))
    assert applicable_citations(alert(sanctions_hit=1, score=0.2)) == ["POL-01", "POL-09"]
    assert applicable_citations(alert(score=0.1, amount_usd=100)) == ["POL-08", "POL-09"]
    assert "POL-03" in applicable_citations(alert(pep_hit=1, score=0.1))
    assert "POL-04" in applicable_citations(alert(amount_usd=10000, score=0.1))
    assert "POL-05" in applicable_citations(alert(alert_type="structuring", amount_usd=500, score=0.1))
    assert "POL-07" in applicable_citations(alert(kyc_complete=0, score=0.1))
    assert applicable_citations(alert()) == ["POL-08", "POL-09"]
    assert "POL-06" in allowed_citations(alert())
    assert applicable_citations(alert(sanctions_hit=1))[-1] == "POL-09"


def test_restricted_and_approval_gate():
    assert is_restricted(alert(sanctions_hit=1)) is True
    assert is_restricted(alert(pep_hit=1)) is True
    assert is_restricted(alert(score=0.85)) is True
    assert is_restricted(alert(amount_usd=10000)) is True
    assert is_restricted(alert(alert_type="structuring", amount_usd=3000)) is True
    assert is_restricted(alert(score=0.1, amount_usd=100)) is False

    # unrestricted low-risk dismissal may proceed without approval
    assert requires_human_approval(alert(), "dismiss") is False
    # any dismissal of a restricted alert still requires approval
    assert requires_human_approval(alert(sanctions_hit=1), "dismiss") is True
    assert requires_human_approval(alert(pep_hit=1), "dismiss") is True
    # every non-dismissal requires approval
    for d in ("request_info", "edd", "escalate"):
        assert requires_human_approval(alert(), d) is True
