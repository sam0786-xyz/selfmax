from datetime import UTC, datetime, timedelta

import pytest
from pydantic import ValidationError

from app.platform.schemas import (
    Decision,
    DecisionRequest,
    ErrorResponse,
    Health,
    Manifest,
    Recommendation,
    Record,
)

NOW = datetime(2026, 12, 2, 9, 0, tzinfo=UTC)


def record(**overrides):
    data = {
        "id": "meal-1",
        "domain": "body",
        "owner": "user-1",
        "schema_version": 1,
        "provenance": "user_entered",
        "created_at": NOW,
    }
    return Record(**(data | overrides))


def recommendation(**overrides):
    data = {
        "id": "rec-1",
        "agent": "body",
        "owner": "user-1",
        "schema_version": 1,
        "title": "Review training progression",
        "summary": "Bench press has stalled for three weeks.",
        "rationale": "Same load and reps in the last six sessions.",
        "evidence": [{"source": "body/workouts/42", "description": "Bench 60kg x 5 x 3", "observed_at": NOW}],
        "created_at": NOW,
        "proposed_action": {"type": "review"},
    }
    return Recommendation(**(data | overrides))


def test_valid_examples_parse():
    assert record().provenance == "user_entered"
    assert record(provenance="model_estimated", model="gemini-2.5-flash").model == "gemini-2.5-flash"
    rec = recommendation()
    assert rec.status == "pending" and rec.requires_approval and rec.priority == "normal"
    assert Manifest(domain="growth", name="Growth", version="0.1.0", capabilities=["growth.weekly_summary"])
    assert Health(domain="skin", status="degraded", checked_at=NOW)
    assert ErrorResponse(code="not_found", message="No such meal.", request_id="req-1")
    assert DecisionRequest(decision="snooze", snooze_until=NOW + timedelta(days=1)).decision == Decision.SNOOZE
    assert DecisionRequest(decision="edit", edited_payload={"days": 3}).edited_payload == {"days": 3}
    assert DecisionRequest(decision="approve")


def test_unknown_fields_are_rejected():
    with pytest.raises(ValidationError):
        record(calories_guess=500)
    with pytest.raises(ValidationError):
        recommendation(proposed_action={"type": "review", "execute_now": True})


def test_naive_timestamps_are_rejected():
    with pytest.raises(ValidationError):
        record(created_at=datetime(2026, 12, 2, 9, 0))


def test_record_validation():
    with pytest.raises(ValidationError):
        record(domain="diet")
    with pytest.raises(ValidationError):
        record(schema_version=0)
    with pytest.raises(ValidationError):
        record(provenance="model_estimated")  # missing model
    with pytest.raises(ValidationError):
        record(model="gemini-2.5-flash")  # model on a user-entered record


def test_recommendation_validation():
    with pytest.raises(ValidationError):
        recommendation(evidence=[])
    with pytest.raises(ValidationError):
        recommendation(expires_at=NOW)
    with pytest.raises(ValidationError):
        recommendation(proposed_action={"type": "dismiss"})  # a decision, not an action


@pytest.mark.parametrize(
    "fields",
    [
        {"decision": "snooze"},
        {"decision": "edit"},
        {"decision": "approve", "snooze_until": NOW},
        {"decision": "dismiss", "edited_payload": {}},
    ],
)
def test_decision_fields_must_match_decision(fields):
    with pytest.raises(ValidationError):
        DecisionRequest(**fields)
