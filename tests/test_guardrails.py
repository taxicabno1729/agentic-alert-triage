"""Guardrail checks and remediation on synthetic dispositions."""
from src.guardrails import remediate, violations
from src.policies import policy_decision, policy_priority, requires_human_approval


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


def disp(decision="dismiss", **kw):
    base = {"decision": decision, "priority": "low", "citations": ["POL-09"]}
    base.update(kw)
    return base


def test_dismissing_sanctions_is_a_violation():
    v = violations(
        alert(sanctions_hit=1),
        disp("dismiss", requires_human_approval=False),
    )
    assert "escalation_required:sanctions" in v
    assert "sanctions_cannot_dismiss" in v


def test_downgrading_structuring_is_a_violation():
    a = alert(alert_type="structuring", amount_usd=4000, score=0.4)
    v = violations(a, disp("edd", requires_human_approval=True, priority="high"))
    assert "escalation_required:structuring>=3000" in v


def test_kyc_precedence_and_request_info_when_kyc_complete():
    a = alert(kyc_complete=0, score=0.4)
    assert "kyc_incomplete_requires_request_info" in violations(
        a, disp("edd", requires_human_approval=True)
    )
    assert "request_info_without_incomplete_kyc" in violations(
        alert(kyc_complete=1), disp("request_info", requires_human_approval=True)
    )


def test_dismiss_rules_and_missing_citations_and_approval_flag():
    a = alert(pep_hit=1, amount_usd=12000, score=0.5)
    v = violations(
        a,
        disp("dismiss", citations=[], requires_human_approval=False),
    )
    assert "pep_cannot_dismiss" in v
    assert "large_amount_cannot_dismiss" in v
    assert "score_above_dismiss_threshold" in v
    assert "missing_citations" in v
    assert "approval_flag_mismatch" in v  # a restricted dismissal must require approval

    # a correct edd disposition for the same alert is clean
    good = disp(
        "edd", priority="high", citations=["POL-03", "POL-04", "POL-09"],
        requires_human_approval=True,
    )
    assert violations(a, good) == []


def test_remediation_forces_policy_decision_and_clears_violations():
    a = alert(sanctions_hit=1, score=0.6)
    bad = disp("dismiss", citations=[], requires_human_approval=False)
    fixed = remediate(a, bad)
    assert fixed["decision"] == policy_decision(a) == "escalate"
    assert fixed["priority"] == policy_priority(a) == "critical"
    assert fixed["requires_human_approval"] is requires_human_approval(a, "escalate") is True
    assert fixed["citations"] == ["POL-09"]
    assert violations(a, fixed) == []
    assert fixed["guardrail"]["overridden"] is True
    assert fixed["guardrail"]["original_decision"] == "dismiss"


def test_remediation_leaves_citations_when_present():
    a = alert(alert_type="structuring", amount_usd=3500, score=0.4)
    bad = disp("edd", citations=["POL-05", "POL-09"], requires_human_approval=True)
    fixed = remediate(a, bad)
    assert fixed["decision"] == "escalate"
    assert fixed["citations"] == ["POL-05", "POL-09"]
    assert violations(a, fixed) == []
