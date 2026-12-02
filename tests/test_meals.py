from datetime import UTC, date, datetime

import pytest

from app.body import meals
from app.body.meals import Meal, MealEstimate, MealItem, daily_totals
from app.body.store import get_meal_store
from app.platform import model
from tests.conftest import AUTH, MemoryStore

ROTI = {"name": "Roti", "portion": "2 rotis (~80 g)", "calories_kcal": 240, "protein_g": 8, "carbs_g": 48, "fat_g": 2}
DAL = {"name": "Dal", "portion": "1 katori (~150 ml)", "calories_kcal": 150, "protein_g": 9, "carbs_g": 20, "fat_g": 4}


@pytest.fixture
def store(client):
    memory = MemoryStore(date_field="eaten_on")
    client.app.dependency_overrides[get_meal_store] = lambda: memory
    yield memory
    client.app.dependency_overrides.clear()


def fake_model(monkeypatch, items=None, error=None):
    sent = []

    def call_model(task, system, prompt, schema):
        sent.append((task, prompt))
        if error:
            raise model.ModelUnavailable(error)
        return MealEstimate(items=[MealItem(**i) for i in (items if items is not None else [ROTI, DAL])]), "test-model"

    monkeypatch.setattr(model, "call_model", call_model)
    return sent


def save(client, model_name="test-model", eaten_on="2026-12-02", items=(ROTI, DAL)):
    body = {"eaten_on": eaten_on, "description": "2 rotis and dal", "items": list(items), "model": model_name}
    return client.post("/v1/body/meals", headers=AUTH, json=body)


class TestEstimate:
    def test_returns_an_unsaved_draft(self, client, store, monkeypatch):
        sent = fake_model(monkeypatch)
        response = client.post("/v1/body/meals/estimate", headers=AUTH, json={"description": "  2 rotis and dal "})

        assert response.status_code == 200
        assert response.json() == {"description": "2 rotis and dal", "items": [ROTI, DAL], "model": "test-model"}
        assert sent == [("body.meal_estimate", "2 rotis and dal")]  # only the description is sent
        assert store.records == {}

    @pytest.mark.parametrize("reason, status", [("limit_reached", 429), ("failed", 503), ("not_configured", 503)])
    def test_model_unavailable(self, client, store, monkeypatch, reason, status):
        fake_model(monkeypatch, error=reason)
        response = client.post("/v1/body/meals/estimate", headers=AUTH, json={"description": "dal"})
        assert response.status_code == status
        assert "by hand" in response.json()["message"]

    def test_no_food_found(self, client, store, monkeypatch):
        fake_model(monkeypatch, items=[])
        response = client.post("/v1/body/meals/estimate", headers=AUTH, json={"description": "hello"})
        assert response.status_code == 422

    def test_requires_access(self, client, store, monkeypatch):
        sent = fake_model(monkeypatch)
        assert client.post("/v1/body/meals/estimate", json={"description": "dal"}).status_code == 401
        assert sent == []

    def test_long_description_is_rejected_before_the_model(self, client, store, monkeypatch):
        sent = fake_model(monkeypatch)
        assert client.post("/v1/body/meals/estimate", headers=AUTH, json={"description": "x" * 501}).status_code == 422
        assert sent == []


class TestSave:
    def test_confirmed_estimate_is_model_estimated(self, client, store):
        saved = save(client).json()
        assert saved["provenance"] == "model_estimated"
        assert saved["model"] == "test-model"
        assert saved["items"] == [ROTI, DAL]

    def test_hand_entry_is_user_entered(self, client, store):
        saved = save(client, model_name=None).json()
        assert saved["provenance"] == "user_entered"
        assert saved["model"] is None

    def test_needs_an_item(self, client, store):
        assert save(client, items=()).status_code == 422

    def test_list_days_and_delete(self, client, store):
        first = save(client, eaten_on="2026-12-01", items=(ROTI,)).json()["id"]
        save(client, eaten_on="2026-12-02")
        save(client, eaten_on="2026-12-02", items=(DAL,))

        assert len(client.get("/v1/body/meals", headers=AUTH).json()) == 3
        today, yesterday = client.get("/v1/body/meals/days", headers=AUTH).json()
        assert today == {"eaten_on": "2026-12-02", "meals": 2, "calories_kcal": 540, "protein_g": 26, "carbs_g": 88, "fat_g": 10}
        assert yesterday["calories_kcal"] == 240

        assert client.delete(f"/v1/body/meals/{first}", headers=AUTH).status_code == 204
        assert len(client.get("/v1/body/meals/days", headers=AUTH).json()) == 1


def test_daily_totals_keeps_the_most_recent_days():
    def meal(day):
        return Meal(
            id=f"m{day}", domain="body", owner="me", schema_version=1, provenance="user_entered",
            created_at=datetime(2026, 12, 2, tzinfo=UTC), eaten_on=date(2026, 12, day), description="dal", items=[MealItem(**DAL)],
        )

    totals = daily_totals([meal(1), meal(3), meal(2)], days=2)
    assert [t.eaten_on.day for t in totals] == [3, 2]


def test_meal_prompt_is_registered_as_personal_data():
    assert model.TASKS[meals.TASK].data_class == model.DataClass.PERSONAL
