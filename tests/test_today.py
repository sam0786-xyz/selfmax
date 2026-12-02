from datetime import UTC, datetime

import pytest

from app.body import recommendations as body
from app.finance import recommendations as finance
from app.finance.client import FinanceUnavailable
from app.growth import recommendations as growth
from app.platform import recommendations as recs
from app.platform.recommendations import review
from app.platform.schemas import Domain, Evidence
from app.skin import recommendations as skin
from tests.conftest import AUTH
from tests.test_recommendations import MemoryRecommendations

NOW = datetime(2026, 12, 2, tzinfo=UTC)


def rec(agent, key):
    return review(agent, key, key, "Summary", "Rationale", [Evidence(source="x", description="y")], NOW)


@pytest.fixture
def store(client, monkeypatch):
    monkeypatch.setattr(growth, "current", lambda today, now: [])
    monkeypatch.setattr(skin, "current", lambda today, now: [])
    memory = MemoryRecommendations()
    client.app.dependency_overrides[recs.get_recommendation_store] = lambda: memory
    yield memory
    client.app.dependency_overrides.clear()


def agents(response):
    return {a["domain"]: a["status"] for a in response.json()["agents"]}


def test_collects_from_every_agent(client, store, monkeypatch):
    async def finance_current(today, now):
        return [rec(Domain.FINANCE, "finance.x")]

    monkeypatch.setattr(finance, "current", finance_current)
    monkeypatch.setattr(body, "current", lambda today, now: [rec(Domain.BODY, "body.y")])
    monkeypatch.setattr(growth, "current", lambda today, now: [rec(Domain.GROWTH, "growth.z")])

    response = client.get("/v1/today", headers=AUTH)
    assert response.status_code == 200
    assert sorted(r["title"] for r in response.json()["recommendations"]) == ["body.y", "finance.x", "growth.z"]
    assert agents(response) == {"finance": "ok", "body": "ok", "growth": "ok", "skin": "ok"}
    assert len(store.stored) == 3


def test_one_agent_failing_does_not_hide_the_others(client, store, monkeypatch):
    async def finance_down(today, now):
        raise FinanceUnavailable("HTTPStatusError 503")

    def body_down(today, now):
        raise RuntimeError("firestore")

    monkeypatch.setattr(finance, "current", finance_down)
    monkeypatch.setattr(body, "current", lambda today, now: [rec(Domain.BODY, "body.y")])
    response = client.get("/v1/today", headers=AUTH)
    assert agents(response) == {"finance": "down", "body": "ok", "growth": "ok", "skin": "ok"}
    assert [r["title"] for r in response.json()["recommendations"]] == ["body.y"]

    monkeypatch.setattr(body, "current", body_down)
    response = client.get("/v1/today", headers=AUTH)
    assert response.status_code == 200
    assert agents(response) == {"finance": "down", "body": "down", "growth": "ok", "skin": "ok"}


def test_requires_access(client, store):
    assert client.get("/v1/today").status_code == 401
