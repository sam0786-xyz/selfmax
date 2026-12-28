from datetime import date, timedelta

import pytest

from app.body import recovery, routes, store
from app.body.meals import Targets
from app.platform import ocr
from tests.conftest import AUTH, MemoryStore
from tests.test_meals import save

TODAY = date(2026, 12, 29)
URL = "/v1/body/recovery"


@pytest.fixture
def api(client, monkeypatch):
    readings = MemoryStore("day")
    food = MemoryStore("eaten_on")
    client.app.dependency_overrides[store.get_recovery_store] = lambda: readings
    client.app.dependency_overrides[store.get_meal_store] = lambda: food
    monkeypatch.setattr(store.TargetsStore, "get", lambda self: Targets(protein_g=15, goal="Maintenance"))
    monkeypatch.setattr(routes, "_today", lambda: TODAY)
    yield client
    client.app.dependency_overrides.clear()


def put(api, metrics, revision=0, days=0, **kwargs):
    day = (TODAY - timedelta(days=days)).isoformat()
    return api.put(URL, headers=AUTH, json=dict(day=day, revision=revision, metrics=metrics, **kwargs))


def read(api):
    return api.get(URL, headers=AUTH).json()


def test_private_preview_does_not_write(api, monkeypatch):
    assert api.get(URL).status_code == 401
    assert api.post(URL + "/preview", json={"data": "test"}).status_code == 401
    assert api.post(URL + "/preview", headers=AUTH, json={"data": "??"}).status_code == 422
    text = """Yesterday
Sleep score 87/100
Sleep duration 7h 32m
Deep sleep 1h 14m
Recovery 63  Effort 32
Steps 10,200
Active Calories 410
Total Calories Burned 2,407
Heart rate variability 54 ms
SpO₂ 97%
Distance 5.6 km"""
    monkeypatch.setattr(ocr, "read_image", lambda encoded: text)
    result = api.post(URL + "/preview", headers=AUTH, json={"data": "test"}).json()
    assert result["day"] == "2026-12-28"
    assert result["metrics"] == dict(
        sleep_score=87,
        sleep_minutes=452,
        deep_minutes=74,
        recovery=63,
        effort=32,
        steps=10200,
        active_kcal=410,
        total_kcal=2407,
        hrv=54,
        spo2=97,
        distance_km=5.6,
    )
    assert read(api)["days"][1]["revision"] == 0


def test_uncertain_fields_are_not_invented():
    result = recovery.preview("Today Yesterday Recovery 23 Recovery 76 Effort 111 Calories 300 Distance 500 m", TODAY)
    assert result == {"day": None, "metrics": {}, "unclear": ["recovery", "effort"]}


def test_reviewed_daily_totals_and_late_food(api):
    assert save(api, eaten_on=TODAY.isoformat()).status_code == 201
    assert put(api, {"active_kcal": 350, "recovery": 22}).status_code == 200
    assert read(api)["days"][0]["balance"] is None
    assert put(api, {"resting_kcal": 1000}, 1).status_code == 200
    assert read(api)["days"][0]["balance"] == -960
    assert read(api)["count"] == 0
    assert put(api, {"total_kcal": 1400}, 2, complete=True, food_kcal=390).status_code == 200
    r = read(api)
    assert r["week_balance"] == -1010 and r["count"] == 1
    assert r["goal"] == "Maintenance"
    assert r["reasons"] == ["Low recovery"]
    assert r["days"][0]["burned"] == 1400
    assert put(api, {"total_kcal": 1420}, 2).status_code == 409
    save(api, eaten_on=TODAY.isoformat())
    assert read(api)["week_balance"] is None
    assert put(api, {"total_kcal": None}, 3, complete=True, food_kcal=390).status_code == 422
    assert put(api, {"total_kcal": None}, 3).status_code == 200
    assert read(api)["days"][0]["burned"] == 1350


def test_invalid_or_partial_readings(api):
    for metrics in [{}, {"sleep_score": 101}, {"effort": -1}, {"total_kcal": 200, "active_kcal": 220}]:
        assert put(api, metrics).status_code == 422
    assert put(api, {"steps": 60}, days=-1).status_code == 422
    assert put(api, {"steps": 60}, days=28).status_code == 422
    assert put(api, {"total_kcal": 1700}, complete=True).status_code == 422
    assert put(api, {"steps": 6000, "effort": 89, "sleep_score": 36}).status_code == 200
    assert read(api)["reasons"] == ["Low sleep score", "High effort already today"]


def test_trends_do_not_fill_missing_days(api):
    for i in (0, 1, 2, 7, 8, 9):
        assert put(api, {"sleep_score": 90 if i < 7 else 70}, days=i).status_code == 200
    r = read(api)
    assert "90 over 3 days, versus 70" in r["insights"][0]
    assert r["week_balance"] is None
