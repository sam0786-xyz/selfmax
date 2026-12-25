import base64
from datetime import UTC, date, datetime

import pytest

from app.body import meals
from app.body.meals import Meal, MealEstimate, MealItem, MealPhotoEstimate, daily_totals
from app.body.store import get_meal_store
from app.platform import model
from app.platform.images import InvalidImage
from tests.conftest import AUTH, MemoryStore

ROTI = {"name": "Roti", "portion": "2 rotis (~80 g)", "calories_kcal": 240, "protein_g": 8, "carbs_g": 48, "fat_g": 2}
DAL = {"name": "Dal", "portion": "1 katori (~150 ml)", "calories_kcal": 150, "protein_g": 9, "carbs_g": 20, "fat_g": 4}


@pytest.fixture
def store(client):
    memory = MemoryStore(date_field="eaten_on")
    client.app.dependency_overrides[get_meal_store] = lambda: memory
    yield memory
    client.app.dependency_overrides.clear()


def fake_model(monkeypatch, items=None, error=None, questions=()):
    sent = []

    def call_model(task, system, prompt, schema):
        sent.append((task, prompt))
        if error:
            raise model.ModelUnavailable(error)
        found = [MealItem(**i) for i in (items if items is not None else [ROTI, DAL])]
        return MealEstimate(items=found, questions=list(questions)), "test-model"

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
        assert response.json() == {"description": "2 rotis and dal", "items": [ROTI, DAL], "model": "test-model", "questions": []}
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


THREE_ROTIS = {**ROTI, "portion": "3 rotis (~120 g)", "calories_kcal": 360, "protein_g": 12, "carbs_g": 72, "fat_g": 3}


class TestRecheck:
    def body(self, **extra):
        changed = {**ROTI, "portion": "3 rotis (~120 g)", "changed": True}
        return {"description": "Rotis and dal", "items": [changed, DAL], **extra}

    def test_sends_the_corrected_items_and_returns_a_new_draft(self, client, store, monkeypatch):
        sent = fake_model(monkeypatch, items=[THREE_ROTIS, DAL])
        response = client.post("/v1/body/meals/recheck", headers=AUTH, json=self.body())
        assert response.status_code == 200
        assert response.json()["items"] == [THREE_ROTIS, DAL]
        ((task, prompt),) = sent
        assert task == "body.meal_recheck"
        assert prompt.splitlines() == [
            "Meal: Rotis and dal",
            "Items:",
            "- Roti | 3 rotis (~120 g) | 240 kcal, protein 8 g, carbs 48 g, fat 2 g | CHANGED by the user",
            "- Dal | 1 katori (~150 ml) | 150 kcal, protein 9 g, carbs 20 g, fat 4 g",
        ]
        assert store.records == {}

    def test_questions_and_answers(self, client, store, monkeypatch):
        sent = fake_model(monkeypatch, questions=["Was the dal cooked with ghee?"])
        asked = client.post("/v1/body/meals/recheck", headers=AUTH, json=self.body()).json()
        assert asked["questions"] == ["Was the dal cooked with ghee?"]

        answers = [{"question": "Was the dal cooked with ghee?", "answer": "Yes, a spoon of ghee"}]
        client.post("/v1/body/meals/recheck", headers=AUTH, json=self.body(answers=answers))
        assert "- Q: Was the dal cooked with ghee? A: Yes, a spoon of ghee" in sent[-1][1]

    def test_an_item_not_estimated_yet(self, client, store, monkeypatch):
        sent = fake_model(monkeypatch)
        body = {"description": "Curd", "items": [{"name": "Curd", "portion": "1 bowl", "changed": True}]}
        assert client.post("/v1/body/meals/recheck", headers=AUTH, json=body).status_code == 200
        assert "- Curd | 1 bowl | not estimated yet | CHANGED by the user" in sent[0][1]

    @pytest.mark.parametrize(
        "extra",
        [
            {"items": []},
            {"answers": [{"question": "q", "answer": "a"}] * 4},
            {"answers": [{"question": "q", "answer": "x" * 201}]},
        ],
    )
    def test_invalid_is_rejected_before_the_model(self, client, store, monkeypatch, extra):
        sent = fake_model(monkeypatch)
        assert client.post("/v1/body/meals/recheck", headers=AUTH, json=self.body(**extra)).status_code == 422
        assert sent == []

    def test_requires_access(self, client, store, monkeypatch):
        sent = fake_model(monkeypatch)
        assert client.post("/v1/body/meals/recheck", json=self.body()).status_code == 401
        assert sent == []


def fake_photo_model(monkeypatch, description="Roti with dal", error=None):
    sent = []

    def call_model(task, system, prompt, schema, image=None):
        sent.append((task, prompt, image))
        if error:
            raise error
        return MealPhotoEstimate(description=description, items=[MealItem(**ROTI), MealItem(**DAL)]), "test-model"

    monkeypatch.setattr(model, "call_model", call_model)
    return sent


def estimate_photo(client, image=b"jpeg-bytes", note=None):
    body = {"image_base64": base64.b64encode(image).decode(), "note": note}
    return client.post("/v1/body/meals/estimate-photo", headers=AUTH, json=body)


class TestPhotoEstimate:
    def test_returns_an_unsaved_draft(self, client, store, monkeypatch):
        sent = fake_photo_model(monkeypatch)
        response = estimate_photo(client, note=" ate half ")

        assert response.status_code == 200
        assert response.json() == {"description": "Roti with dal", "items": [ROTI, DAL], "model": "test-model", "questions": []}
        assert sent == [("body.meal_photo_estimate", "Note from the user: ate half", b"jpeg-bytes")]
        assert store.records == {}

    def test_without_a_note(self, client, store, monkeypatch):
        sent = fake_photo_model(monkeypatch, description="")
        response = estimate_photo(client)
        assert sent[0][1] == "No note."
        assert response.json()["description"] == "Meal from a photo"

    def test_bad_base64(self, client, store, monkeypatch):
        sent = fake_photo_model(monkeypatch)
        response = client.post("/v1/body/meals/estimate-photo", headers=AUTH, json={"image_base64": "not base64!"})
        assert response.status_code == 422
        assert sent == []

    def test_unreadable_image(self, client, store, monkeypatch):
        fake_photo_model(monkeypatch, error=InvalidImage("That file is not a supported image."))
        response = estimate_photo(client)
        assert response.status_code == 422
        assert response.json()["message"] == "That file is not a supported image."

    def test_limit_reached(self, client, store, monkeypatch):
        fake_photo_model(monkeypatch, error=model.ModelUnavailable("limit_reached"))
        assert estimate_photo(client).status_code == 429

    def test_requires_access(self, client, store, monkeypatch):
        sent = fake_photo_model(monkeypatch)
        assert client.post("/v1/body/meals/estimate-photo", json={"image_base64": "aGk="}).status_code == 401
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


class TestTargets:
    @pytest.fixture
    def targets(self, client):
        from app.body.store import get_targets_store

        class Memory:
            value = None

            def get(self):
                return self.value or meals.Targets()

            def set(self, targets):
                self.value = targets

        memory = Memory()
        client.app.dependency_overrides[get_targets_store] = lambda: memory
        yield memory
        client.app.dependency_overrides.clear()

    def test_unset_then_set(self, client, targets):
        unset = {"calories_kcal": None, "protein_g": None, "carbs_g": None, "fat_g": None}
        assert client.get("/v1/body/targets", headers=AUTH).json() == unset
        sent = {"calories_kcal": 2200, "protein_g": 140, "carbs_g": 215, "fat_g": 60}
        assert client.put("/v1/body/targets", headers=AUTH, json=sent).status_code == 200
        assert client.get("/v1/body/targets", headers=AUTH).json() == sent

    def test_out_of_range(self, client, targets):
        assert client.put("/v1/body/targets", headers=AUTH, json={"protein_g": 5000}).status_code == 422
        assert client.put("/v1/body/targets", headers=AUTH, json={"carbs_g": 5}).status_code == 422
        assert client.put("/v1/body/targets", headers=AUTH, json={"fat_g": 900}).status_code == 422


def test_correct_meal_keeps_identity_and_estimate(client, store):
    previous = save(client).json()
    url = "/v1/body/meals/" + previous["id"]
    body = {"description": "Dal", "items": [DAL], "eaten_on": "2026-12-01"}
    assert client.put(url, json=body).status_code == 401
    corrected = client.put(url, headers=AUTH, json=body).json()
    assert corrected["model"] == previous["model"]
    assert corrected["created_at"] == previous["created_at"]
    assert corrected["items"] == [DAL]
    assert len(store.records) == 1
