"""Today's workout plan: the weekly split, carried-on exercises with their next weights, top-ups, stalls and recovery."""

from datetime import date

from app.body import plan, routes
from app.body.exercises import CATALOGUE
from app.body.plan import plan_for
from app.body.workouts import BodyPart
from tests.conftest import AUTH
from tests.test_body import store, workout  # noqa: F401  (fixture)

MON, TUE, SUN = date(2026, 12, 7), date(2026, 12, 8), date(2026, 12, 13)
BB = ("back", "biceps")


def parts(*names):
    return [BodyPart(n) for n in names]


def names(day_plan):
    return [e.name for e in day_plan.exercises]


def test_every_staple_is_in_the_exercise_list():
    listed = {e.name for e in CATALOGUE}
    assert all(name in listed for staples in plan.STAPLES.values() for name in staples)


def test_weekly_split_and_rest_day():
    assert plan_for(MON, []).label == "Back + Biceps"
    assert plan_for(TUE, []).label == "Chest + Triceps"
    assert plan_for(date(2026, 12, 9), []).label == "Shoulders + Legs"
    assert plan_for(date(2026, 12, 10), []).label == "Back + Biceps"  # the week repeats from Thursday
    sunday = plan_for(SUN, [])
    assert sunday.rest and sunday.exercises == []


def test_after_a_missed_day_the_rotation_carries_on():
    saturday = workout(date(2026, 12, 5), "Barbell back squat: 80x8", body_parts=("shoulders", "legs"))
    assert plan_for(MON, [saturday]).label == "Back + Biceps"  # on schedule: no note
    assert not any(n.startswith("Usually") for n in plan_for(MON, [saturday]).notes)
    # Monday missed: Tuesday suggests Back + Biceps, not the usual Chest + Triceps.
    tuesday = plan_for(TUE, [saturday])
    assert tuesday.label == "Back + Biceps"
    assert tuesday.notes[0] == ("Usually Chest + Triceps on Tuesday, but your last session was Shoulders + Legs on Sat 05 Dec, "
                                "so Back + Biceps is next.")
    # A split already logged today stays as the plan, marked done.
    monday = workout(MON, "Lat pulldown: 50x10", body_parts=BB)
    assert plan_for(MON, [saturday, monday]).label == "Back + Biceps" and plan_for(MON, [saturday, monday]).done
    assert plan_for(TUE, [saturday, monday]).label == "Chest + Triceps"
    assert plan_for(SUN, [saturday]).rest  # Sunday stays rest


def test_any_group_can_be_planned():
    chosen = plan_for(SUN, [], parts=parts("chest", "biceps", "cardio"))
    assert (chosen.label, chosen.rest) == ("Chest + Biceps", False)
    assert sum(e.body_part == "chest" for e in chosen.exercises) == 3
    core = plan_for(MON, [workout(date(2026, 12, 1), "Plank: 0x60", body_parts=("core",))], parts=parts("core"))
    assert names(core) == ["Plank"]  # no staples for core: only what was done last time


def test_first_plan_is_staples_only():
    first = plan_for(MON, [])
    assert names(first) == ["Lat pulldown", "Seated cable row", "Dumbbell row (one arm)", "EZ-bar curl", "Incline dumbbell curl"]
    assert all(e.weight_kg is None and e.sets == 3 and e.reps == "8–12" for e in first.exercises)
    assert any("First Back + Biceps plan" in n for n in first.notes)


def test_carries_on_from_the_last_session_of_the_split_with_next_weights():
    text = "Lat pulldown: 50x12x3\nBarbell row: 40x10, 40x9, 40x8\nHammer curl: 10x12x4\nMy cable thing: 20x10"
    last = workout(date(2026, 12, 3), text, body_parts=BB)
    day = plan_for(MON, [last], parts=parts(*BB))
    by_name = {e.name: e for e in day.exercises}
    assert names(day)[:2] == ["Lat pulldown", "Barbell row"]
    assert by_name["Lat pulldown"].weight_kg == 52.5  # every set reached 12
    assert by_name["Barbell row"].weight_kg == 40  # keep until every set reaches 12
    assert by_name["Hammer curl"].sets == 4
    assert names(day)[-1] == "My cable thing" and by_name["My cable thing"].body_part is None
    # Back is topped up to 3 and biceps to 2 with staples not already planned.
    assert sum(e.body_part == "back" for e in day.exercises) == 3
    assert sum(e.body_part == "biceps" for e in day.exercises) == 2
    assert "Seated cable row" in by_name and by_name["Seated cable row"].note.startswith("Added for balance.")


def test_stalled_exercise_is_flagged_with_a_swap():
    sessions = [workout(date(2026, 11, d), "Lat pulldown: 50x10x3", minutes=d, body_parts=BB) for d in (23, 26, 30)]
    lat = next(e for e in plan_for(MON, sessions, parts=parts(*BB)).exercises if e.name == "Lat pulldown")
    assert "Stuck at 50 kg for 3 sessions" in lat.note and "swap for Seated cable row" in lat.note


def test_recovery_note_and_done():
    yesterday = workout(date(2026, 12, 6), "Barbell curl: 20x10", body_parts=("biceps",))
    assert any(n.startswith("Biceps was trained on Sun 06 Dec") for n in plan_for(MON, [yesterday]).notes)
    logged_today = workout(MON, "Lat pulldown: 50x10", body_parts=BB)
    assert plan_for(MON, [logged_today]).done
    assert not plan_for(MON, [yesterday]).done


def test_route(client, store, monkeypatch):  # noqa: F811
    monkeypatch.setattr(routes, "_today", lambda: TUE)
    response = client.get("/v1/body/plan", headers=AUTH)
    assert response.status_code == 200
    assert response.json()["label"] == "Chest + Triceps"
    chosen = client.get("/v1/body/plan?parts=shoulders&parts=legs", headers=AUTH).json()
    assert chosen["label"] == "Shoulders + Legs"
    assert client.get("/v1/body/plan?parts=arms", headers=AUTH).status_code == 422
    assert client.get("/v1/body/plan").status_code == 401
