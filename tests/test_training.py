from datetime import date, timedelta

import pytest

from app.body import plan, routes
from app.body.insights import summarize_workout
from app.body.store import get_store
from app.body.workouts import BodyPart
from tests.conftest import AUTH, MemoryStore
from tests.test_body import workout

MON = date(2026, 12, 7)
URL = "/v1/body/workouts/" + "f" * 32


@pytest.fixture
def records(client, monkeypatch):
    store = MemoryStore()
    client.app.dependency_overrides[get_store] = lambda: store
    monkeypatch.setattr(routes, "_today", lambda: MON)
    yield store
    client.app.dependency_overrides.clear()


def test_draft_is_not_a_session(client, records):
    body = dict(performed_on=str(MON), body_parts=["back", "biceps"], log="Lat pulldown: 50x10", status="draft", revision=1)
    assert client.put(URL, headers=AUTH, json=body).status_code == 200
    for path in ["workouts", "workouts/progress"]:
        assert client.get("/v1/body/" + path, headers=AUTH).json() == []
    assert not client.get("/v1/body/plan", headers=AUTH).json()["done"]
    assert client.get(URL + "/summary", headers=AUTH).status_code == 404
    assert client.put(URL, headers=AUTH, json={**body, "status": "finished", "revision": 2}).status_code == 200
    assert client.put(URL, headers=AUTH, json=body).status_code == 409
    assert client.get("/v1/body/plan", headers=AUTH).json()["done"]
    assert len(client.get("/v1/body/workouts", headers=AUTH).json()) == 1


def test_partial_overlap_and_future_date(client, records):
    body = dict(performed_on=str(MON), body_parts=["biceps"], log="Hammer curl: 10x10")
    assert client.post("/v1/body/workouts", headers=AUTH, json=body).status_code == 201
    assert not client.get("/v1/body/plan", headers=AUTH).json()["done"]
    body["performed_on"] = str(MON + timedelta(days=1))
    assert client.post("/v1/body/workouts", headers=AUTH, json=body).status_code == 422


def test_same_target_and_alias():
    w = workout(MON, "Bench press: 50x12, 50x10, 50x8", body_parts=["chest", "triceps"])
    p = plan.plan_for(MON + timedelta(days=3), [w], w.body_parts)
    assert not {"Bench press", "Barbell bench press"} <= {e.name for e in p.exercises}
    ex = next(e for e in p.exercises if "bench press" in e.name.lower())
    top = next(s for s in ex.sets if s.kind == "top")
    target = summarize_workout(w, []).next[0]
    assert (target.weight_kg, target.reps) == (top.weight_kg, top.reps)
    assert target.reps != "13+"


def test_short_session_does_not_replace_the_template():
    full = workout(MON, "Lat pulldown: 30x10x4", body_parts=[BodyPart.BACK])
    short = workout(MON + timedelta(days=1), "Lat pulldown: 35x8", body_parts=[BodyPart.BACK])
    short.session.short = True
    p = plan.plan_for(MON + timedelta(days=4), [full, short], full.body_parts)
    assert len(p.exercises[0].sets) == 4
    assert p.exercises[0].weight_kg == 35
    short.session.short = False
    short.session.planned_sets = 4
    assert len(plan.plan_for(MON + timedelta(days=4), [full, short], full.body_parts).exercises[0].sets) == 4


def test_training_snapshot_and_profile(client, records):
    from app.body.store import get_training_store
    from app.body.workouts import TrainingProfile

    class Settings:
        value = TrainingProfile()

        def get(self):
            return self.value

        def set(self, profile):
            self.value = profile

    settings = Settings()
    client.app.dependency_overrides[get_training_store] = lambda: settings
    url = "/v1/body/training"
    assert client.get(url).status_code == 401
    assert client.put(url + "/profile", headers=AUTH, json={"days": []}).status_code == 422
    profile = {"days": [0, 2, 4], "lifts": {"lat pulldown": {"step": 5, "high": 10}, "ez-bar curl": {"preference": "exclude"}}}
    assert client.put(url + "/profile", headers=AUTH, json=profile).status_code == 200
    body = dict(performed_on="2026-12-03", body_parts=["back"], log="Lat pulldown: 50x10")
    assert client.put(URL, headers=AUTH, json=body).status_code == 200
    data = client.get(url, headers=AUTH).json()
    assert len(data["workouts"]) == 1
    seconds = sum(e["seconds"] for e in data["plan"]["exercises"])
    assert (seconds + 59) // 60 == data["plan"]["minutes"]
    assert data["plan"]["exercises"][0]["weight_kg"] == 55
    assert all(e["name"] != "EZ-bar curl" for e in data["plan"]["exercises"])
    summary = client.get(url + "/" + "f" * 32 + "/summary", headers=AUTH).json()
    assert summary["next"][0]["weight_kg"] == 55
    assert data["progress"][0]["target_reps"] == summary["next"][0]["reps"] == "8–10"
    assert client.get("/v1/body/plan", headers=AUTH).json() == data["plan"]
    assert client.get("/v1/body/workouts/progress", headers=AUTH).json() == data["progress"]
    assert client.get(URL + "/summary", headers=AUTH).json() == summary


def test_clear_only_draft_set_and_preserve_finished(client, records):
    body = dict(performed_on=str(MON), body_parts=["back"], log="Lat pulldown: 50x10", status="draft", revision=1)
    assert client.put(URL, headers=AUTH, json=body).status_code == 200
    empty = {**body, "log": None, "exercises": [], "revision": 2}
    assert client.put(URL, headers=AUTH, json=empty).status_code == 200
    assert records.get("f" * 32).exercises == []
    assert client.put(URL, headers=AUTH, json={**empty, "status": "finished"}).status_code == 422
    assert client.put(URL, headers=AUTH, json={**body, "status": "finished", "revision": 3}).status_code == 200
    assert client.put(URL, headers=AUTH, json={**empty, "revision": 4}).status_code == 409


def test_no_stall_on_increase_and_warmups_excluded():
    from app.body.insights import training_week
    from app.body.workouts import TrainingProfile, summarize_progress

    sessions = [workout(MON - timedelta(days=d), "Lat pulldown: 55x5, 50x12", body_parts=["back"]) for d in (3, 6, 9)]
    for w in sessions:
        w.exercises[0].sets[0].kind = "warm-up"
    assert summarize_progress(sessions)[0].suggested_weight_kg == 52.5
    assert "Stuck" not in plan.plan_for(MON, sessions).exercises[0].note
    result = training_week(MON, sessions, TrainingProfile())
    assert next(m for m in result["muscles"] if m["muscle"] == "Back")["sets"] == 2
    sessions[0].exercises[0].effort = "Max"
    assert summarize_progress(sessions)[0].suggested_weight_kg == 50


def test_goal_and_override_apply_to_plan_and_summary():
    from app.body.workouts import TrainingProfile

    profile = TrainingProfile(goal="Strength", experience="New", lifts={"pull-up": {"preference": "exclude"}})
    initial = plan.plan_for(MON, [], profile=profile).exercises[0]
    assert len(initial.sets) == 2
    assert initial.sets[-1].reps == "5–8"
    assert "Pull-up" not in initial.alternatives
    session = workout(MON - timedelta(days=3), "Lat pulldown: 50x8", body_parts=["back", "biceps"])
    ex = plan.plan_for(MON, [session], session.body_parts, profile=profile).exercises[0]
    assert ex.weight_kg == summarize_workout(session, [], profile).next[0].weight_kg == 52.5
    assert "reached 8" in ex.note
    assert "back-off" not in ex.note


def test_workout_saved_before_drafts_existed_can_stay_open(client, records):
    old = dict(performed_on=str(MON), body_parts=["back"], log="Lat pulldown: 50x10")
    assert client.put(URL, headers=AUTH, json=old).json()["revision"] == 0
    assert client.put(URL, headers=AUTH, json={**old, "status": "draft", "revision": 1}).status_code == 200
    assert client.put(URL, headers=AUTH, json={**old, "status": "finished", "revision": 2}).status_code == 200
