"""The mock planner is a documented heuristic: check its known error modes."""
from src.planner import MockPlanner
from src.policies import policy_decision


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


def test_planner_matches_policy_on_clear_cases():
    p = MockPlanner()
    assert p.decide(alert(sanctions_hit=1)) == "escalate"
    assert p.decide(alert(score=0.45)) == "edd"
    assert p.decide(alert(score=0.1, amount_usd=500)) == "dismiss"
    assert p.decide(alert(kyc_complete=0, score=0.1)) == "request_info"
    assert p.decide(alert(score=0.9)) == "escalate"


def test_planner_over_escalates_threshold_edges():
    p = MockPlanner()
    # policy: 0.80-0.85 is EDD; planner escalates from 0.80
    a = alert(score=0.82)
    assert policy_decision(a) == "edd" and p.decide(a) == "escalate"
    # policy: amount >= 10,000 is EDD without another trigger; planner escalates
    b = alert(amount_usd=12000, score=0.5)
    assert policy_decision(b) == "edd" and p.decide(b) == "escalate"


def test_planner_misses_under_escalation_rules_that_guardrail_must_fix():
    p = MockPlanner()
    # structuring >= 3,000 requires escalation; planner says edd
    a = alert(alert_type="structuring", amount_usd=4000, score=0.4)
    assert policy_decision(a) == "escalate" and p.decide(a) == "edd"
    # incomplete KYC checked before score escalation; policy escalates
    b = alert(kyc_complete=0, score=0.9)
    assert policy_decision(b) == "escalate" and p.decide(b) == "request_info"


def test_needs_priority_heuristic_errors_on_small_amounts():
    p = MockPlanner()
    assert p.needs_priority(alert(score=0.1, amount_usd=500)) is False
    # low-priority alert above 2,000: planner calls priority though policy priority is low
    a = alert(score=0.1, amount_usd=5000)
    assert p.needs_priority(a) is True  # expected_tools omits compute_priority for low priority
    assert p.needs_priority(alert(score=0.3, amount_usd=500)) is True


def test_policy_query_mentions_salient_triggers():
    p = MockPlanner()
    q = p.policy_query(alert(sanctions_hit=1, score=0.9, amount_usd=15000))
    assert "sanctions hit" in q and "0.85" in q and "10,000" in q
    assert "sanctions hit" in p.policy_query(alert(sanctions_hit=1))
    assert "3,000" in p.policy_query(alert(alert_type="structuring"))
    assert "kyc" in p.policy_query(alert(kyc_complete=0))
    assert "dismissal" in p.policy_query(alert(score=0.1))
