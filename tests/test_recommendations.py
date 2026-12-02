from datetime import UTC, datetime, timedelta

import pytest

from app.platform import recommendations as recs
from app.platform.recommendations import StoredRecommendation, decide, review, sync
from app.platform.schemas import ActionType, Decision, DecisionRequest, Domain, Evidence, Priority, ProposedAction
from tests.conftest import AUTH

NOW = datetime(2026, 12, 2, 9, tzinfo=UTC)
EVIDENCE = [Evidence(source="body/workouts/1", description="A workout")]


class MemoryRecommendations:
    def __init__(self):
        self.stored: dict[str, StoredRecommendation] = {}
        self.puts = 0

    def get_many(self, ids):
        return {i: self.stored[i] for i in ids if i in self.stored}

    def put(self, stored):
        self.puts += 1
        self.stored[stored.recommendation.id] = stored


class MemoryAudit:
    def __init__(self):
        self.entries = []

    def record(self, entry):
        self.entries.append(entry)


def rec(key="body.test:1", title="Title", priority=Priority.NORMAL, now=NOW, agent=Domain.BODY):
    return review(agent, key, title, "Summary", "Rationale", EVIDENCE, now, priority=priority)


@pytest.fixture
def store():
    return MemoryRecommendations()


@pytest.fixture
def audit():
    return MemoryAudit()


def test_id_is_stable_per_key():
    assert rec("a").id == rec("a").id != rec("b").id
    assert len(rec("a").id) == 32


class TestSync:
    def test_new_recommendations_are_stored_and_shown_by_priority(self, store):
        low, high = rec("k:low", priority=Priority.LOW), rec("k:high", priority=Priority.HIGH)
        assert [r.id for r in sync(store, [low, high], NOW)] == [high.id, low.id]
        assert set(store.stored) == {low.id, high.id}

    def test_unchanged_proposal_is_not_rewritten(self, store):
        sync(store, [rec()], NOW)
        sync(store, [rec(now=NOW + timedelta(hours=1))], NOW + timedelta(hours=1))
        assert store.puts == 1  # creation time is kept, so nothing changed

    def test_wording_refreshes_but_decisions_and_creation_time_stay(self, store, audit):
        sync(store, [rec(title="8 days")], NOW)
        decide(store, audit, rec().id, DecisionRequest(decision=Decision.DISMISS), NOW, "r1")

        assert sync(store, [rec(title="9 days", now=NOW + timedelta(days=1))], NOW + timedelta(days=1)) == []
        kept = store.stored[rec().id].recommendation
        assert kept.title == "9 days"
        assert kept.status == "dismissed"
        assert kept.created_at == NOW

    def test_snoozed_returns_when_due(self, store, audit):
        sync(store, [rec()], NOW)
        decide(store, audit, rec().id, DecisionRequest(decision=Decision.SNOOZE, snooze_until=NOW + timedelta(days=1)), NOW, "r1")
        assert sync(store, [rec()], NOW + timedelta(hours=23)) == []
        assert [r.id for r in sync(store, [rec()], NOW + timedelta(days=1))] == [rec().id]

    def test_resolved_condition_is_not_shown(self, store):
        sync(store, [rec("k:1")], NOW)
        assert sync(store, [], NOW) == []


class TestDecide:
    def setup_stored(self, store, recommendation=None):
        sync(store, [recommendation or rec()], NOW)
        return (recommendation or rec()).id

    def test_approve_review_executes_and_audits(self, store, audit):
        rid = self.setup_stored(store)
        result = decide(store, audit, rid, DecisionRequest(decision=Decision.APPROVE), NOW, "req-1")
        assert result.status == "executed"
        (entry,) = audit.entries
        assert (entry.decision, entry.outcome, entry.action_type, entry.request_id) == ("approve", "acknowledged", "review", "req-1")

    def test_decided_cannot_be_decided_again(self, store, audit):
        rid = self.setup_stored(store)
        decide(store, audit, rid, DecisionRequest(decision=Decision.DISMISS), NOW, "r1")
        with pytest.raises(Exception) as raised:
            decide(store, audit, rid, DecisionRequest(decision=Decision.APPROVE), NOW, "r2")
        assert raised.value.status_code == 409

    def test_action_not_allowed_for_agent_is_refused_and_audited(self, store, audit):
        risky = rec().model_copy(update={"proposed_action": ProposedAction(type=ActionType.WATCHLIST, payload={"ticker": "X"})})
        rid = self.setup_stored(store, risky)
        with pytest.raises(Exception) as raised:
            decide(store, audit, rid, DecisionRequest(decision=Decision.APPROVE), NOW, "r1")
        assert raised.value.status_code == 403
        assert [e.outcome for e in audit.entries] == ["refused"]
        assert store.stored[rid].recommendation.status == "pending"

    def test_allowed_type_without_executor_is_refused(self, store, audit, monkeypatch):
        monkeypatch.setitem(recs.ALLOWED_ACTIONS, Domain.BODY, {ActionType.REVIEW, ActionType.SCHEDULE})
        scheduled = rec().model_copy(update={"proposed_action": ProposedAction(type=ActionType.SCHEDULE)})
        rid = self.setup_stored(store, scheduled)
        with pytest.raises(Exception) as raised:
            decide(store, audit, rid, DecisionRequest(decision=Decision.APPROVE), NOW, "r1")
        assert raised.value.status_code == 403

    def test_other_owner_is_refused(self, store, audit):
        rid = self.setup_stored(store, rec().model_copy(update={"owner": "someone-else"}))
        with pytest.raises(Exception) as raised:
            decide(store, audit, rid, DecisionRequest(decision=Decision.APPROVE), NOW, "r1")
        assert raised.value.status_code == 403

    def test_edit_keeps_it_pending_with_new_payload(self, store, audit):
        rid = self.setup_stored(store)
        result = decide(store, audit, rid, DecisionRequest(decision=Decision.EDIT, edited_payload={"note": "x"}), NOW, "r1")
        assert result.status == "pending"
        assert result.proposed_action.payload == {"note": "x"}
        assert sync(store, [rec()], NOW)[0].proposed_action.payload == {"note": "x"}  # an edit survives refresh

    def test_snooze_must_be_in_the_future(self, store, audit):
        rid = self.setup_stored(store)
        with pytest.raises(Exception) as raised:
            decide(store, audit, rid, DecisionRequest(decision=Decision.SNOOZE, snooze_until=NOW - timedelta(minutes=1)), NOW, "r1")
        assert raised.value.status_code == 422


class TestRoute:
    @pytest.fixture
    def wired(self, client, store, audit):
        client.app.dependency_overrides[recs.get_recommendation_store] = lambda: store
        client.app.dependency_overrides[recs.get_audit_log] = lambda: audit
        yield
        client.app.dependency_overrides.clear()

    def test_decision(self, client, store, audit, wired):
        sync(store, [rec()], NOW)
        response = client.post(f"/v1/recommendations/{rec().id}/decision", headers=AUTH, json={"decision": "dismiss"})
        assert response.status_code == 200
        assert response.json()["status"] == "dismissed"
        assert audit.entries[0].request_id == response.headers["X-Request-ID"]

    def test_unknown_and_malformed(self, client, store, audit, wired):
        assert client.post(f"/v1/recommendations/{'0' * 32}/decision", headers=AUTH, json={"decision": "dismiss"}).status_code == 404
        assert client.post("/v1/recommendations/bad/decision", headers=AUTH, json={"decision": "dismiss"}).status_code == 422
        # snooze without a time is rejected by the schema
        assert client.post(f"/v1/recommendations/{'0' * 32}/decision", headers=AUTH, json={"decision": "snooze"}).status_code == 422

    def test_requires_access(self, client, store, audit, wired):
        assert client.post(f"/v1/recommendations/{rec().id}/decision", json={"decision": "dismiss"}).status_code == 401
