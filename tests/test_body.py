from datetime import UTC, date, datetime, timedelta

import pytest

from app.body.store import get_checkin_store, get_store
from app.body.workouts import (
    BodyPart,
    Exercise,
    Suggestion,
    Workout,
    format_log,
    parse_log,
    suggest_load,
    summarize_progress,
    summarize_splits,
)
from tests.conftest import AUTH, MemoryStore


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

    def test_cardio_lines(self):
        (run,) = parse_log("Treadmill: 20 min, 3.5 km")
        assert (run.minutes, run.distance_km, run.sets) == (20, 3.5, [])
        assert format_log(parse_log("Bike: 15min")) == "Bike: 15 min"
        for bad in ("Run: 3 km", "Run: 20 min, 40x10", "Run: 0 min"):
            with pytest.raises(ValueError):
                parse_log(bad)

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
        assert [(h.performed_on.day, h.weight_kg, h.reps) for h in squat.history] == [(20, 110, 3), (27, 100, 5), (1, 105, 5)]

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


class TestLoadSuggestion:
    @pytest.mark.parametrize(
        "top, reps, expected",
        [
            (20, [12, 12, 12], (Suggestion.INCREASE, 22.5)),  # every set at the target: add a step
            (20, [12, 11, 10], (Suggestion.KEEP, 20)),  # not there yet: same weight, more reps
            (20, [8, 6], (Suggestion.KEEP, 20)),
            (20, [8, 5], (Suggestion.DECREASE, 17.5)),  # a set fell well short: about 10% lighter
            (100, [6, 4], (Suggestion.DECREASE, 90)),
            (100, [5, 5, 5], (Suggestion.KEEP, 100)),  # steady low reps: a heavy plan, not a struggle
            (2.5, [3], (Suggestion.KEEP, 2.5)),  # nothing lighter to drop to
            (0, [5], None),  # bodyweight
        ],
    )
    def test_double_progression(self, top, reps, expected):
        assert suggest_load(top, reps) == expected

    def test_progress_uses_sets_at_the_top_weight(self):
        (row,) = summarize_progress([workout(date(2026, 12, 1), "Row: 40x15, 50x12x2")])
        assert row.last_top_reps == [12, 12]
        assert (row.suggestion, row.suggested_weight_kg) == (Suggestion.INCREASE, 52.5)
        (pullup,) = summarize_progress([workout(date(2026, 12, 1), "Pull-up: 0x10x3")])
        assert (pullup.suggestion, pullup.suggested_weight_kg) == (None, None)


@pytest.fixture
def checkins(client):
    memory = MemoryStore(date_field="checked_on")
    client.app.dependency_overrides[get_checkin_store] = lambda: memory
    yield memory
    client.app.dependency_overrides.clear()


class TestCheckIns:
    def test_requires_access(self, client, checkins):
        assert client.get("/v1/body/checkins").status_code == 401
        assert client.post("/v1/body/checkins", json={"checked_on": "2026-12-01", "photos_taken": True}).status_code == 401

    def test_add_list_and_delete(self, client, checkins):
        body = {"checked_on": "2026-12-01", "weight_kg": 72.4, "waist_cm": 81, "photos_taken": True, "notes": "  morning  "}
        response = client.post("/v1/body/checkins", headers=AUTH, json=body)
        assert response.status_code == 201
        saved = response.json()
        assert (saved["weight_kg"], saved["notes"], saved["provenance"]) == (72.4, "morning", "user_entered")
        assert [c["id"] for c in client.get("/v1/body/checkins", headers=AUTH).json()] == [saved["id"]]
        assert client.delete(f"/v1/body/checkins/{saved['id']}", headers=AUTH).status_code == 204
        assert client.delete(f"/v1/body/checkins/{saved['id']}", headers=AUTH).status_code == 404

    @pytest.mark.parametrize(
        "body",
        [
            {"checked_on": "2026-12-01"},  # nothing recorded
            {"checked_on": "2026-12-01", "notes": "   "},
            {"checked_on": "2026-12-01", "weight_kg": 5},
            {"checked_on": "2099-01-01", "photos_taken": True},  # future
        ],
    )
    def test_invalid_is_422(self, client, checkins, body):
        assert client.post("/v1/body/checkins", headers=AUTH, json=body).status_code == 422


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
        assert store.records == {}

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
        back = splits["Back + Biceps"]
        assert (back["body_parts"], back["last_performed_on"]) == (["back", "biceps"], "2026-12-02")
        assert back["log"] == "Pull-up: 0x10x3\nCurl: 12.5x10x3"
        assert [e["name"] for e in back["exercises"]] == ["Pull-up", "Curl"]
        assert back["exercises"][1]["sets"][0] == {"weight_kg": 12.5, "reps": 10}
        assert (splits["Chest + Triceps"]["log"], splits["Chest + Triceps"]["exercises"]) == ("", [])

    def test_structured_sets_and_cardio(self, client, store):
        body = {
            "performed_on": "2026-12-02",
            "body_parts": ["chest", "cardio"],
            "exercises": [
                {"name": " Barbell  bench press ", "sets": [{"weight_kg": 40, "reps": 10}, {"weight_kg": 45, "reps": 8}]},
                {"name": "Treadmill (run)", "minutes": 20, "distance_km": 3},
            ],
        }
        response = client.post("/v1/body/workouts", headers=AUTH, json=body)
        assert response.status_code == 201
        bench, run = response.json()["exercises"]
        assert bench["name"] == "Barbell bench press" and len(bench["sets"]) == 2
        assert (run["minutes"], run["distance_km"], run["sets"]) == (20, 3, [])
        assert response.json()["body_parts"] == ["chest"]  # cardio alongside other parts is not its own split
        assert client.get("/v1/body/splits", headers=AUTH).json()["Chest"]["log"] == (
            "Barbell bench press: 40x10, 45x8\nTreadmill (run): 20 min, 3 km"
        )
        assert [p["name"] for p in client.get("/v1/body/workouts/progress", headers=AUTH).json()] == ["Barbell bench press"]

    @pytest.mark.parametrize(
        "exercise",
        [
            {"name": "Bench", "sets": []},  # neither sets nor minutes
            {"name": "Run", "minutes": 20, "sets": [{"weight_kg": 0, "reps": 1}]},  # both
            {"name": "Run", "distance_km": 3},  # distance without minutes
            {"name": "Bench", "sets": [{"weight_kg": 40, "reps": 0}]},
        ],
    )
    def test_invalid_structured_exercise_is_422(self, client, store, exercise):
        body = {"performed_on": "2026-12-02", "body_parts": ["chest"], "exercises": [exercise]}
        assert client.post("/v1/body/workouts", headers=AUTH, json=body).status_code == 422

    def test_log_or_exercises_not_both(self, client, store):
        body = {"performed_on": "2026-12-02", "body_parts": ["chest"], "log": "Bench: 40x10",
                "exercises": [{"name": "Bench", "sets": [{"weight_kg": 40, "reps": 10}]}]}
        assert client.post("/v1/body/workouts", headers=AUTH, json=body).status_code == 422

    def test_exercise_catalogue(self, client, store):
        catalogue = client.get("/v1/body/exercises", headers=AUTH).json()
        names = [e["name"] for e in catalogue]
        assert len(names) == len(set(names)) > 100
        assert {e["body_part"] for e in catalogue} == {p.value for p in BodyPart}
        assert {e["kind"] for e in catalogue if e["body_part"] == "cardio"} == {"cardio"}

    def test_saving_again_updates_the_same_workout(self, client, store):
        url = f"/v1/body/workouts/{'a' * 32}"
        bench = {"name": "Bench", "sets": [{"weight_kg": 40, "reps": 10}]}
        body = {"performed_on": "2026-12-02", "body_parts": ["chest"], "exercises": [bench]}
        first = client.put(url, headers=AUTH, json=body)
        assert first.status_code == 200 and first.json()["id"] == "a" * 32

        bench["sets"].append({"weight_kg": 45, "reps": 8})
        second = client.put(url, headers=AUTH, json=body).json()
        assert second["created_at"] == first.json()["created_at"]
        (saved,) = client.get("/v1/body/workouts", headers=AUTH).json()
        assert len(saved["exercises"][0]["sets"]) == 2

        assert client.put(url, json=body).status_code == 401
        assert client.put("/v1/body/workouts/not-an-id", headers=AUTH, json=body).status_code == 422

    def test_delete(self, client, store):
        workout_id = log(client, "Squat: 100x5").json()["id"]
        assert client.delete(f"/v1/body/workouts/{workout_id}", headers=AUTH).status_code == 204
        assert client.delete(f"/v1/body/workouts/{workout_id}", headers=AUTH).status_code == 404
        assert client.delete("/v1/body/workouts/not-an-id", headers=AUTH).status_code == 422


class TestAssisted:
    def test_less_assistance_is_progress(self):
        assert suggest_load(30, [12, 12], assisted=True) == (Suggestion.INCREASE, 25)
        assert suggest_load(5, [12], assisted=True) == (Suggestion.INCREASE, 0)  # next: no assistance
        assert suggest_load(30, [10, 4], assisted=True) == (Suggestion.DECREASE, 35)  # more help
        assert suggest_load(30, [10, 9], assisted=True) == (Suggestion.KEEP, 30)
        assert suggest_load(0, [8], assisted=True) is None

    def test_progress_tracks_the_least_assistance(self):
        older = workout(date(2026, 11, 20), "Assisted pull-up machine: 45x10, 40x8", minutes=1)
        newer = workout(date(2026, 11, 27), "Assisted pull-up machine: 40x12, 35x12")
        (p,) = summarize_progress([older, newer])
        assert p.assisted and (p.last_top_weight_kg, p.previous_top_weight_kg, p.best_top_weight_kg) == (35, 40, 35)
        assert (p.suggestion, p.suggested_weight_kg) == (Suggestion.INCREASE, 30)
        assert [h.weight_kg for h in p.history] == [40, 35]


class TestCardioSegments:
    def test_totals_follow_from_segments(self):
        run = Exercise(name="Treadmill", segments=[
            {"minutes": 5, "speed_kmh": 5, "incline_pct": 0}, {"minutes": 20, "speed_kmh": 5.5, "incline_pct": 12},
        ])
        assert (run.minutes, run.distance_km) == (25, 2.25)
        no_speed = Exercise(name="Treadmill", segments=[{"minutes": 10, "incline_pct": 8}])
        assert (no_speed.minutes, no_speed.distance_km) == (10, None)

    def test_log_round_trip(self):
        text = "Treadmill: 5 min @ 5 km/h 0%, 20 min @ 5.5 km/h 12%, 5 min @ 10%"
        (run,) = parse_log(text)
        assert [(s.minutes, s.speed_kmh, s.incline_pct) for s in run.segments] == [(5, 5, 0), (20, 5.5, 12), (5, None, 10)]
        assert run.minutes == 30 and run.distance_km is None  # one segment has no speed
        assert format_log([run]) == text

    @pytest.mark.parametrize("line", ["Treadmill: 5 min @ 5 km/h, 20 min", "Treadmill: 5 min @ 50 km/h", "Treadmill: 5 min @ 5 km/h, 60x8"])
    def test_bad_segments(self, line):
        with pytest.raises(ValueError):
            parse_log(line)

    def test_segments_through_the_api(self, client, store):
        body = {"performed_on": "2026-12-02", "body_parts": ["cardio"], "exercises": [
            {"name": "Treadmill", "segments": [
                {"minutes": 10, "speed_kmh": 6, "incline_pct": 2}, {"minutes": 15, "speed_kmh": 5, "incline_pct": 10},
            ]},
        ]}
        response = client.post("/v1/body/workouts", headers=AUTH, json=body)
        assert response.status_code == 201
        (run,) = response.json()["exercises"]
        assert (run["minutes"], run["distance_km"], len(run["segments"])) == (25, 2.25, 2)
        assert client.get("/v1/body/splits", headers=AUTH).json()["Cardio"]["log"] == "Treadmill: 10 min @ 6 km/h 2%, 15 min @ 5 km/h 10%"
