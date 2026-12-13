"""Today's workout plan: the weekly split, slots per muscle, set-by-set targets, assisted machines, stalls and recovery."""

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


def sets(exercise):
    return [(s.kind, s.weight_kg, s.reps) for s in exercise.sets]


def by_name(day_plan):
    return {e.name: e for e in day_plan.exercises}


def test_every_slot_option_is_in_the_exercise_list():
    listed = {e.name for e in CATALOGUE}
    assert all(name in listed for slots in plan.SLOTS.values() for _, options in slots for name in options)


def test_weekly_split_and_rest_day():
    assert plan_for(MON, []).label == "Back + Biceps"
    assert plan_for(TUE, []).label == "Chest + Triceps"
    assert plan_for(date(2026, 12, 9), []).label == "Shoulders + Legs"
    assert plan_for(date(2026, 12, 10), []).label == "Back + Biceps"  # the week repeats from Thursday
    sunday = plan_for(SUN, [])
    assert sunday.rest and sunday.exercises == []


def test_first_plan_covers_every_slot():
    first = plan_for(MON, [])
    assert names(first) == ["Lat pulldown", "Seated cable row", "Dumbbell row (one arm)", "EZ-bar curl", "Incline dumbbell curl"]
    assert any("First Back + Biceps plan" in n for n in first.notes)
    legs = plan_for(date(2026, 12, 9), [])
    assert names(legs)[3:] == ["Barbell back squat", "Romanian deadlift", "Leg extension", "Standing calf raise"]  # quads, hams, calves
    # New exercises: build up to a top set, no weights yet.
    assert sets(first.exercises[0]) == [("build-up", None, "12"), ("build-up", None, "10"), ("top", None, "8–12")]


def test_sets_build_up_to_the_top_set_at_next_weight():
    text = "Lat pulldown: 40x12, 45x10, 50x12\nBarbell row: 40x10, 40x9, 40x8\nHammer curl: 10x12x4\nMy cable thing: 20x10"
    day = plan_for(MON, [workout(date(2026, 12, 3), text, body_parts=BB)], parts=parts(*BB))
    lat, row = by_name(day)["Lat pulldown"], by_name(day)["Barbell row"]
    # First lighter, second a little heavier, third the top set: 50 reached 12, so 52.5.
    assert sets(lat) == [("build-up", 40, "12"), ("build-up", 45, "10"), ("top", 52.5, "8–12")]  # 80% and 90%, to the plate
    assert lat.weight_kg == 52.5 and "Your top set reached 12: go up to 52.5 kg." in lat.note
    assert row.weight_kg == 40 and [s.kind for s in row.sets] == ["build-up", "build-up", "top"]
    assert [s.kind for s in by_name(day)["Hammer curl"].sets] == ["build-up", "build-up", "top", "top"]  # 4 sets kept
    assert names(day)[-1] == "My cable thing" and by_name(day)["My cable thing"].body_part is None
    # Barbell row covers the row slot, so only the one-arm slot and the heavy-curl slot are added.
    assert names(day)[:4] == ["Lat pulldown", "Barbell row", "Dumbbell row (one arm)", "Hammer curl"]
    assert by_name(day)["EZ-bar curl"].note.startswith("Added for a heavy curl.")


def test_a_fading_top_set_ends_with_a_back_off_set():
    day = plan_for(MON, [workout(date(2026, 12, 3), "Lat pulldown: 60x9, 60x7, 60x5", body_parts=BB)], parts=parts(*BB))
    lat = by_name(day)["Lat pulldown"]
    # Reps fell under 6, so the top set drops about 10% to 52.5 kg. Lower, then the top set, then lower again.
    assert sets(lat) == [("build-up", 45, "10"), ("top", 52.5, "8–12"), ("back-off", 42.5, "10–15")]
    assert "Too heavy for now: use 52.5 kg" in lat.note and "lighter back-off set" in lat.note


def test_assisted_machine_progresses_by_less_assistance():
    text = "Assisted pull-up machine: 40x12, 35x12, 30x12"
    day = plan_for(MON, [workout(date(2026, 12, 3), text, body_parts=BB)], parts=parts(*BB))
    assisted = by_name(day)["Assisted pull-up machine"]
    assert assisted.assisted and assisted.weight_kg == 25  # 30 kg assistance done for 12: 5 kg less help
    assert "Your top set reached 12: drop to 25 kg assistance." in assisted.note
    # Build-up sets have more assistance, so they are easier.
    assert sets(assisted) == [("build-up", 30, "12"), ("build-up", 30, "10"), ("top", 25, "8–12")]
    assert "Lat pulldown" not in names(day)  # it fills the vertical-pull slot


def test_stalled_exercise_is_flagged_with_a_swap_from_its_slot():
    sessions = [workout(date(2026, 11, d), "Lat pulldown: 50x10x3", minutes=d, body_parts=BB) for d in (23, 26, 30)]
    lat = by_name(plan_for(MON, sessions, parts=parts(*BB)))["Lat pulldown"]
    assert "Stuck at 50 kg for 3 sessions" in lat.note and "swap for Pull-up" in lat.note


def test_recovery_note_and_done():
    yesterday = workout(date(2026, 12, 6), "Barbell curl: 20x10", body_parts=("biceps",))
    assert any(n.startswith("Biceps was trained on Sun 06 Dec") for n in plan_for(MON, [yesterday]).notes)
    logged_today = workout(MON, "Lat pulldown: 50x10", body_parts=BB)
    assert plan_for(MON, [logged_today]).done
    assert not plan_for(MON, [yesterday]).done


def test_an_added_exercise_is_the_one_done_most_recently():
    earlier = workout(date(2026, 11, 20), "Hack squat machine: 80x10x3", body_parts=("legs",))
    legs = plan_for(date(2026, 12, 9), [earlier], parts=parts("legs"))
    assert names(legs)[0] == "Hack squat machine"  # you have done it, so it can progress
    assert legs.exercises[0].weight_kg == 80


def test_after_a_missed_day_the_rotation_carries_on():
    saturday = workout(date(2026, 12, 5), "Barbell back squat: 80x8", body_parts=("shoulders", "legs"))
    assert plan_for(MON, [saturday]).label == "Back + Biceps"  # on schedule: no note
    assert not any(n.startswith("Usually") for n in plan_for(MON, [saturday]).notes)
    tuesday = plan_for(TUE, [saturday])
    assert tuesday.label == "Back + Biceps"
    assert tuesday.notes[0] == ("Usually Chest + Triceps on Tuesday, but your last session was Shoulders + Legs on Sat 05 Dec, "
                                "so Back + Biceps is next.")
    monday = workout(MON, "Lat pulldown: 50x10", body_parts=BB)
    assert plan_for(MON, [saturday, monday]).label == "Back + Biceps" and plan_for(MON, [saturday, monday]).done
    assert plan_for(TUE, [saturday, monday]).label == "Chest + Triceps"
    assert plan_for(SUN, [saturday]).rest


def test_any_group_can_be_planned():
    chosen = plan_for(SUN, [], parts=parts("chest", "biceps", "cardio"))
    assert (chosen.label, chosen.rest) == ("Chest + Biceps", False)
    assert sum(e.body_part == "chest" for e in chosen.exercises) == 3
    core = plan_for(MON, [workout(date(2026, 12, 1), "Plank: 0x60", body_parts=("core",))], parts=parts("core"))
    assert names(core) == ["Plank"]  # no slots for core: only what was done last time
    assert sets(core.exercises[0])[-1] == ("top", 0, "8–12")  # bodyweight


def test_route(client, store, monkeypatch):  # noqa: F811
    monkeypatch.setattr(routes, "_today", lambda: TUE)
    response = client.get("/v1/body/plan", headers=AUTH)
    assert response.status_code == 200
    assert response.json()["label"] == "Chest + Triceps"
    chosen = client.get("/v1/body/plan?parts=shoulders&parts=legs", headers=AUTH).json()
    assert chosen["label"] == "Shoulders + Legs"
    assert client.get("/v1/body/plan?parts=arms", headers=AUTH).status_code == 422
    assert client.get("/v1/body/plan").status_code == 401
