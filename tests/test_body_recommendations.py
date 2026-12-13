from datetime import UTC, date, datetime, timedelta

from app.body.checkins import CheckIn
from app.body.meals import Meal, MealItem, Targets
from app.body.recommendations import propose, weekly_checkin
from app.body.workouts import Workout, parse_log

TODAY = date(2026, 12, 20)
NOW = datetime(2026, 12, 20, 9, tzinfo=UTC)
NO_TARGETS = Targets()


def workout(days_ago, parts, log, n=0):
    day = TODAY - timedelta(days=days_ago)
    return Workout(
        id=f"w{days_ago}-{n}", domain="body", owner="me", schema_version=1, provenance="user_entered",
        created_at=datetime.combine(day, datetime.min.time(), UTC) + timedelta(minutes=n),
        performed_on=day, body_parts=parts, exercises=parse_log(log),
    )


def meal(days_ago, kcal, protein, n=0, carbs=50, fat=10):
    day = TODAY - timedelta(days=days_ago)
    item = MealItem(name="Food", portion="1 plate", calories_kcal=kcal, protein_g=protein, carbs_g=carbs, fat_g=fat)
    return Meal(
        id=f"m{days_ago}-{n}", domain="body", owner="me", schema_version=1, provenance="user_entered",
        created_at=NOW, eaten_on=day, description="food", items=[item],
    )


def titles(recommendations):
    return [r.title for r in recommendations]


CHEST, BACK, LEGS = ["chest", "triceps"], ["back", "biceps"], ["shoulders", "legs"]


class TestTrainingBalance:
    def test_routine_split_not_trained_for_a_week(self):
        workouts = [
            workout(20, LEGS, "Squat: 100x5"), workout(9, LEGS, "Squat: 100x5"),
            workout(16, CHEST, "Bench: 60x8"), workout(2, CHEST, "Bench: 60x8"),
            workout(12, BACK, "Row: 50x8"), workout(1, BACK, "Row: 50x8"),
        ]
        (rec,) = propose(workouts, [], NO_TARGETS, TODAY, NOW)
        assert rec.title == "Shoulders + Legs: not trained for 9 days"
        assert rec.summary.startswith("Your last Shoulders + Legs workout was on 11 Dec.")

    def test_one_off_combination_is_ignored(self):
        workouts = [workout(30, ["back", "biceps", "core"], "Row: 45x8"), workout(3, BACK, "Row: 47.5x8"), workout(1, BACK, "Row: 50x8")]
        assert propose(workouts, [], NO_TARGETS, TODAY, NOW) == []

    def test_no_workouts_at_all_is_one_recommendation(self):
        workouts = [workout(10, LEGS, "Squat: 100x5"), workout(12, CHEST, "Bench: 60x8"), workout(20, LEGS, "Squat: 100x5")]
        (rec,) = propose(workouts, [], NO_TARGETS, TODAY, NOW)
        assert rec.title == "No workouts logged for 10 days"
        assert (rec.summary, rec.rationale) == (
            "Your last workout was Shoulders + Legs on 10 Dec.", "No workout has been logged since 10 Dec."
        )

    def test_key_follows_the_last_session(self):
        workouts = [workout(20, LEGS, "Squat: 100x5"), workout(9, LEGS, "Squat: 100x5"), workout(1, BACK, "Row: 50x8")]
        before = propose(workouts, [], NO_TARGETS, TODAY, NOW)
        later = propose(workouts, [], NO_TARGETS, TODAY + timedelta(days=1), NOW)
        assert before[0].id == later[0].id  # same condition: a dismissal holds
        assert later[0].title.endswith("10 days")


class TestProgressionStall:
    def test_assisted_machine_stall_counts_the_least_assistance(self):
        log = "Assisted pull-up machine: 40x10, 30x8"  # 30 kg assistance is the hardest set
        workouts = [workout(d, ["back"], log, n=d) for d in (3, 6, 9)]
        (stall,) = propose(workouts, [], NO_TARGETS, TODAY, NOW)
        assert stall.title == "Assisted pull-up machine: 30 kg assistance for 3 sessions"
        assert "30x8, 30x8, 30x8" in stall.rationale and "5 kg less assistance" in stall.summary

    def test_same_top_set_three_sessions(self):
        workouts = [workout(d, CHEST, "Bench press: 60x8x2, 62.5x6") for d in (1, 4, 8)]
        (stall,) = propose(workouts, [], NO_TARGETS, TODAY, NOW)
        assert stall.title == "Bench press: 62.5 kg for 3 sessions"
        assert "62.5x6, 62.5x6, 62.5x6" in stall.rationale
        assert [e.description for e in stall.evidence] == [f"{d} Dec: top set 62.5x6" for d in (19, 16, 12)]

    def test_more_reps_at_the_same_weight_is_progress(self):
        workouts = [workout(8, CHEST, "Bench: 62.5x6"), workout(4, CHEST, "Bench: 62.5x7"), workout(1, CHEST, "Bench: 62.5x8")]
        assert propose(workouts, [], NO_TARGETS, TODAY, NOW) == []

    def test_weight_went_up(self):
        workouts = [workout(8, CHEST, "Bench: 60x8"), workout(4, CHEST, "Bench: 62.5x6"), workout(1, CHEST, "Bench: 62.5x6")]
        assert propose(workouts, [], NO_TARGETS, TODAY, NOW) == []

    def test_bodyweight_and_old_exercises_are_ignored(self):
        bodyweight = [workout(d, BACK, "Pull-up: 0x10") for d in (1, 4, 6)]
        old = [workout(d, CHEST, "Bench: 60x8") for d in (15, 18, 21)] + [workout(2, CHEST, "Dips: 0x10"), workout(5, CHEST, "Dips: 0x10")]
        assert propose(bodyweight, [], NO_TARGETS, TODAY, NOW) == []
        assert titles(propose(old, [], NO_TARGETS, TODAY, NOW)) == []

    def test_a_new_session_at_the_same_weight_keeps_the_same_recommendation(self):
        three = [workout(d, CHEST, "Bench: 60x8") for d in (2, 4, 6)]
        four = three + [workout(1, CHEST, "Bench: 60x8")]
        assert propose(three, [], NO_TARGETS, TODAY, NOW)[0].id == propose(four, [], NO_TARGETS, TODAY, NOW)[0].id


class TestNutrition:
    TARGETS = Targets(protein_g=140, calories_kcal=2200)

    def test_protein_low_three_days_running(self):
        meals = [meal(d, 1800, p) for d, p in ((1, 90), (2, 100), (3, 110), (4, 150))]
        (low,) = propose([], meals, self.TARGETS, TODAY, NOW)
        assert low.title == "Protein under 140 g for 3 days"
        assert "17 Dec: 110 g, 18 Dec: 100 g, 19 Dec: 90 g" in low.summary

    def test_today_is_not_judged_and_gaps_break_the_run(self):
        meals = [meal(0, 500, 10), meal(1, 1800, 90), meal(2, 1800, 90), meal(4, 1800, 90), meal(5, 1800, 90)]
        assert propose([], meals, self.TARGETS, TODAY, NOW) == []

    def test_calories_over_by_more_than_ten_percent(self):
        meals = [meal(d, 2500, 150) for d in (1, 2, 3)] + [meal(1, 100, 0, n=1)]
        assert titles(propose([], meals, self.TARGETS, TODAY, NOW)) == ["Calories over 2200 kcal for 3 days"]
        near = [meal(d, 2400, 150) for d in (1, 2, 3)]  # within 10%
        assert propose([], near, self.TARGETS, TODAY, NOW) == []

    def test_carbs_and_fat_over_their_limits(self):
        limits = Targets(carbs_g=215, fat_g=60)
        meals = [meal(d, 1800, 150, carbs=260, fat=70) for d in (1, 2, 3)]
        assert titles(propose([], meals, limits, TODAY, NOW)) == ["Carbs over 215 g for 3 days", "Fat over 60 g for 3 days"]
        (carbs, _) = propose([], meals, limits, TODAY, NOW)
        assert "17 Dec: 260 g, 18 Dec: 260 g, 19 Dec: 260 g" in carbs.summary
        near = [meal(d, 1800, 150, carbs=230, fat=65) for d in (1, 2, 3)]  # within 10%
        assert propose([], near, limits, TODAY, NOW) == []

    def test_no_targets_no_checks(self):
        assert propose([], [meal(d, 5000, 0) for d in (1, 2, 3)], NO_TARGETS, TODAY, NOW) == []

    def test_one_recommendation_per_run(self):
        run = [meal(d, 1800, 90) for d in (1, 2, 3)]
        longer = [meal(d, 1800, 90) for d in (0, 1, 2, 3)]
        assert propose([], run, self.TARGETS, TODAY, NOW)[0].id == propose([], longer, self.TARGETS, TODAY + timedelta(days=1), NOW)[0].id


def checkin(days_ago):
    return CheckIn(
        id=f"c{days_ago}", domain="body", owner="me", schema_version=1, provenance="user_entered",
        created_at=NOW, checked_on=TODAY - timedelta(days=days_ago), photos_taken=True,
    )


class TestWeeklyCheckIn:
    def test_due_a_week_after_the_last(self):
        assert weekly_checkin([checkin(6)], [], TODAY, NOW) == []
        (rec,) = weekly_checkin([checkin(7)], [], TODAY, NOW)
        assert rec.title == "Weekly progress check-in"
        assert rec.rationale == "Your last check-in was 7 days ago."

    def test_first_reminder_once_training_is_logged(self):
        assert weekly_checkin([], [], TODAY, NOW) == []
        (rec,) = weekly_checkin([], [workout(3, CHEST, "Bench: 60x8"), workout(10, BACK, "Row: 50x8")], TODAY, NOW)
        assert rec.title == "Start weekly progress check-ins"
        assert rec.evidence[0].source == "body/workouts/w10-0"

    def test_dismissal_lasts_for_the_week(self):
        def key(day):
            return weekly_checkin([checkin(14)], [], day, NOW)[0].id

        assert key(TODAY) == key(TODAY - timedelta(days=6))  # Monday to Sunday 20 Dec: one week
        assert key(TODAY) != key(TODAY + timedelta(days=1))  # a new week asks again
