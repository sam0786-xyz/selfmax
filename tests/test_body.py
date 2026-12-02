from datetime import UTC, date, datetime, timedelta

import pytest

from app.body.store import get_store
from app.body.workouts import BodyPart, Workout, format_log, parse_log, summarize_progress, summarize_splits
from tests.conftest import AUTH


class MemoryStore:
    def __init__(self):
        self.workouts: dict[str, Workout] = {}

    def add(self, workout):
        self.workouts[workout.id] = workout

    def recent(self, limit):
        ordered = sorted(self.workouts.values(), key=lambda w: (w.performed_on, w.created_at), reverse=True)
        return ordered[:limit]

    def delete(self, workout_id):
        return self.workouts.pop(workout_id, None) is not None


@pytest.fixture
def store(client):
    memory = MemoryStore()
    client.app.dependency_overrides[get_store] = lambda: memory
    yield memory
    client.app.dependency_overrides.clear()


def log(client, text, performed_on="2026-12-02", body_parts=("legs",), **extra):
    body = {"performed_on": performed_on, "body_parts": list(body_parts), "log": text, **extra}
    return client.post("/v1/body/workouts", headers=AUTH, json=body)


class TestParseLog:
    def test_sets_reps_and_repeats(self):
        bench, pullup = parse_log("Bench  press: 60x8x3, 62.5 × 6\n\nPull-up: 0x10")
        assert bench.name == "Bench press"
        assert [(s.weight_kg, s.reps) for s in bench.sets] == [(60, 8), (60, 8), (60, 8), (62.5, 6)]
        assert [(s.weight_kg, s.reps) for s in pullup.sets] == [(0, 10)]

    @pytest.mark.parametrize(
        "text, line",
        [
            ("Bench press 60x8", 1),  # no colon
            ("Squat: 100x5\nBench: 60", 2),  # no reps
            ("Squat: 100x0", 1),  # zero reps
            ("Squat: 100x5x51", 1),  # too many sets
            ("Squat: 100x5,", 1),  # trailing comma
            (": 60x8", 1),  # no name
        ],
    )
    def test_bad_line_is_named(self, text, line):
        with pytest.raises(ValueError, match=f"^Line {line}:"):
            parse_log(text)

    def test_empty_log(self):
        with pytest.raises(ValueError, match="empty"):
            parse_log("\n  \n")

    def test_format_log_round_trips(self):
        text = "Bench press: 60x8x3, 62.5x6\nPull-up: 0x10, 0x8, 0x10"
        assert format_log(parse_log(text)) == text


class TestSplits:
    def test_recent_splits_first_then_unlogged_defaults(self):
        splits = summarize_splits([
            workout(date(2026, 11, 28), "Bench press: 60x8x3", body_parts=["triceps", "chest"]),
            workout(date(2026, 12, 1), "Bench press: 62.5x8x3\nDips: 0x12x3", body_parts=["chest", "triceps"]),
            workout(date(2026, 11, 30), "Plank: 0x60", body_parts=["core", "back", "biceps"]),
        ])

        assert list(splits) == ["Chest + Triceps", "Back + Biceps + Core", "Back + Biceps", "Shoulders + Legs"]
        chest = splits["Chest + Triceps"]
        assert chest.body_parts == [BodyPart.CHEST, BodyPart.TRICEPS]
        assert chest.last_performed_on == date(2026, 12, 1)
        assert chest.log == "Bench press: 62.5x8x3\nDips: 0x12x3"  # the latest, ready to edit
        assert splits["Back + Biceps"].log == ""
        assert splits["Back + Biceps"].last_performed_on is None

    def test_body_parts_are_canonical(self):
        w = workout(date(2026, 12, 1), "Curl: 10x12", body_parts=["biceps", "back", "biceps"])
        assert w.body_parts == [BodyPart.BACK, BodyPart.BICEPS]


def workout(performed_on, text, minutes=0, body_parts=("legs",)):
    return Workout(
        id=f"{performed_on}-{minutes}",
        domain="body",
        owner="me",
        schema_version=1,
        provenance="user_entered",
        created_at=datetime(2026, 12, 1, tzinfo=UTC) + timedelta(minutes=minutes),
        performed_on=performed_on,
        body_parts=list(body_parts),
        exercises=parse_log(text),
    )


class TestProgress:
    def test_last_previous_and_best(self):
        progress = summarize_progress([
            workout(date(2026, 11, 20), "Squat: 110x3"),
            workout(date(2026, 11, 27), "squat: 100x5x2\nBench: 60x8"),
            workout(date(2026, 12, 1), "SQUAT: 105x5, 95x8"),
        ])

        squat, bench = progress
        assert squat.name == "SQUAT"  # as written most recently
        assert squat.sessions == 3
        assert squat.last_performed_on == date(2026, 12, 1)
        assert squat.last_top_weight_kg == 105
        assert squat.last_volume_kg == 105 * 5 + 95 * 8
        assert squat.previous_top_weight_kg == 100
        assert squat.best_top_weight_kg == 110
        assert bench.sessions == 1
        assert bench.previous_top_weight_kg is None

    def test_same_exercise_twice_in_one_workout_is_one_session(self):
        (squat,) = summarize_progress([workout(date(2026, 12, 1), "Squat: 100x5\nSquat: 80x10")])
        assert squat.sessions == 1
        assert squat.last_volume_kg == 100 * 5 + 80 * 10

    def test_same_day_uses_latest_created(self):
        (squat,) = summarize_progress([
            workout(date(2026, 12, 1), "Squat: 100x5", minutes=1),
            workout(date(2026, 12, 1), "Squat: 90x5", minutes=0),
        ])
        assert squat.last_top_weight_kg == 100
        assert squat.previous_top_weight_kg == 90


class TestRoutes:
    def test_requires_access(self, client, store):
        assert client.get("/v1/body/workouts").status_code == 401
        body = {"performed_on": "2026-12-02", "body_parts": ["legs"], "log": "Squat: 100x5"}
        assert client.post("/v1/body/workouts", json=body).status_code == 401
        assert client.get("/v1/body/splits").status_code == 401

    def test_log_and_list(self, client, store):
        response = log(client, "Squat: 100x5x3", notes="  felt good  ")
        assert response.status_code == 201
        saved = response.json()
        assert saved["domain"] == "body"
        assert saved["provenance"] == "user_entered"
        assert saved["model"] is None
        assert saved["notes"] == "felt good"
        assert saved["body_parts"] == ["legs"]
        assert len(saved["exercises"][0]["sets"]) == 3

        listed = client.get("/v1/body/workouts", headers=AUTH).json()
        assert [w["id"] for w in listed] == [saved["id"]]

    def test_bad_log_is_422_with_line_number(self, client, store):
        response = log(client, "Squat: 100x5\nBench")
        assert response.status_code == 422
        assert response.json()["message"].startswith("Line 2:")
        assert store.workouts == {}

    @pytest.mark.parametrize(
        "body",
        [
            {"performed_on": "2026-12-02T10:00:00+05:30", "body_parts": ["legs"], "log": "Squat: 100x5"},  # a datetime, not a date
            {"performed_on": "2026-12-02", "body_parts": ["legs"], "log": "Squat: 100x5", "extra": 1},
            {"body_parts": ["legs"], "log": "Squat: 100x5"},
            {"performed_on": "2026-12-02", "log": "Squat: 100x5"},  # no body parts
            {"performed_on": "2026-12-02", "body_parts": [], "log": "Squat: 100x5"},
            {"performed_on": "2026-12-02", "body_parts": ["glutes"], "log": "Squat: 100x5"},
        ],
    )
    def test_invalid_body_is_422(self, client, store, body):
        assert client.post("/v1/body/workouts", headers=AUTH, json=body).status_code == 422

    def test_progress(self, client, store):
        log(client, "Squat: 100x5", performed_on="2026-11-30")
        log(client, "Squat: 105x5", performed_on="2026-12-02")
        (squat,) = client.get("/v1/body/workouts/progress", headers=AUTH).json()
        assert squat["last_top_weight_kg"] == 105
        assert squat["previous_top_weight_kg"] == 100

    def test_splits_start_from_the_last_workout(self, client, store):
        log(client, "Pull-up: 0x10x3\nCurl: 12.5x10x3", body_parts=["biceps", "back"])
        splits = client.get("/v1/body/splits", headers=AUTH).json()
        assert splits["Back + Biceps"] == {
            "body_parts": ["back", "biceps"],
            "last_performed_on": "2026-12-02",
            "log": "Pull-up: 0x10x3\nCurl: 12.5x10x3",
        }
        assert splits["Chest + Triceps"]["log"] == ""

    def test_delete(self, client, store):
        workout_id = log(client, "Squat: 100x5").json()["id"]
        assert client.delete(f"/v1/body/workouts/{workout_id}", headers=AUTH).status_code == 204
        assert client.delete(f"/v1/body/workouts/{workout_id}", headers=AUTH).status_code == 404
        assert client.delete("/v1/body/workouts/not-an-id", headers=AUTH).status_code == 422
