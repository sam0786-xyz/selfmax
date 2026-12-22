from datetime import date

import pytest

from app.body.exercises import CATALOGUE
from app.body.insights import MUSCLES, muscle_of, summarize_workout, weekly_sets
from app.body.store import get_store
from app.body.workouts import BodyPart, WorkoutSet
from tests.conftest import AUTH, MemoryStore
from tests.test_body import workout

CHEST = ["chest", "triceps"]


def kg(weight, reps):
    return WorkoutSet(weight_kg=weight, reps=reps)


class TestSummary:
    def test_volume_bests_and_next(self):
        log = "Barbell bench press: 40x10, 40x9\nPush-up: 0x15\nPec deck (machine fly): 30x12"
        older = workout(date(2026, 12, 1), log, body_parts=CHEST)
        other = workout(date(2026, 12, 3), "Lat pulldown: 50x10", body_parts=["back"])
        new = workout(
            date(2026, 12, 5),
            "Barbell bench press: 42.5x8\nPush-up: 0x18\nPec deck (machine fly): 30x12\nCable crossover: 10x12\nTreadmill: 20 min",
            body_parts=CHEST,
        )
        later = workout(date(2026, 12, 8), "Barbell bench press: 60x10", body_parts=CHEST)  # not compared with

        s = summarize_workout(new, [later, new, other, older])
        assert (s.label, s.exercises, s.sets, s.minutes) == ("Chest + Triceps", 5, 4, 20)
        assert (s.volume_kg, s.previous_on, s.previous_volume_kg) == (42.5 * 8 + 360 + 120, date(2026, 12, 1), 760 + 360)
        # Heavier, and more reps at bodyweight; the same set again or a first session is not a best.
        assert [(b.name, b.set, b.previous) for b in s.bests] == [
            ("Barbell bench press", kg(42.5, 8), kg(40, 10)),
            ("Push-up", kg(0, 18), kg(0, 15)),
        ]
        assert {t.name: (t.weight_kg, t.reps) for t in s.next} == {
            "Barbell bench press": (42.5, "9+"),
            "Push-up": (0, "19+"),
            "Pec deck (machine fly)": (32.5, "8–12"),
            "Cable crossover": (12.5, "8–12"),
        }

    def test_less_assistance_is_a_best_and_not_volume(self):
        older = workout(date(2026, 12, 1), "Assisted pull-up machine: 40x10", body_parts=["back"])
        new = workout(date(2026, 12, 5), "Assisted pull-up machine: 45x12, 35x8", body_parts=["back"])
        s = summarize_workout(new, [older, new])
        assert (s.bests[0].set, s.bests[0].previous, s.volume_kg) == (kg(35, 8), kg(40, 10), 0)
        assert summarize_workout(older, [older, new]).previous_on is None


class TestWeeklySets:
    def test_last_seven_days_by_muscle(self):
        legs = "Barbell back squat: 60x8x3\nLying leg curl: 30x10x3\nSeated calf raise: 20x12x2\nLeg extension: 30x12"
        result = weekly_sets(date(2026, 12, 8), [
            workout(date(2026, 12, 8), legs),
            workout(date(2026, 12, 2), "Face pull: 15x12x3\nMy own lift: 10x10\nPlank: 0x60\nTreadmill: 20 min", body_parts=["back"]),
            workout(date(2026, 12, 1), "Barbell bench press: 40x10x3", body_parts=CHEST),  # 8 days ago
        ])
        assert {m.muscle: m.sets for m in result.muscles if m.sets} == {"Shoulders": 3, "Quads": 4, "Hamstrings": 3, "Calves": 2}
        assert [m.muscle for m in result.muscles] == MUSCLES
        assert result.uncounted == 2

    def test_every_listed_upper_body_exercise_has_a_muscle(self):
        for e in CATALOGUE:
            if e.body_part not in (BodyPart.LEGS, BodyPart.CORE, BodyPart.CARDIO):
                assert muscle_of(e.name) in MUSCLES


def test_rest_between_sets():
    rest = {e.name: e.rest_seconds for e in CATALOGUE}
    assert (rest["Barbell bench press"], rest["Dumbbell lateral raise"], rest["Hammer curl"], rest["Treadmill"]) == (150, 90, 90, 0)


@pytest.fixture
def store(client):
    memory = MemoryStore()
    client.app.dependency_overrides[get_store] = lambda: memory
    yield memory
    client.app.dependency_overrides.clear()


def test_routes(client, store):
    body = {"performed_on": "2026-12-02", "body_parts": ["legs"], "log": "Leg press: 100x10"}
    saved = client.post("/v1/body/workouts", headers=AUTH, json=body).json()
    url = f"/v1/body/workouts/{saved['id']}/summary"
    assert client.get(url).status_code == 401
    assert client.get(url, headers=AUTH).json()["volume_kg"] == 1000
    assert client.get(f"/v1/body/workouts/{'0' * 32}/summary", headers=AUTH).status_code == 404
    weekly = client.get("/v1/body/workouts/weekly-sets", headers=AUTH).json()
    assert (weekly["low"], weekly["high"], len(weekly["muscles"])) == (10, 20, 8)
