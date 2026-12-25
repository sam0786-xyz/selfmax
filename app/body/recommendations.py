"""Body recommendations, from fixed rules over the user's own workouts and meals.
No model is involved. Each recommendation's key names the condition behind it,
so a dismissed one stays dismissed while that condition lasts."""

from collections import Counter
from dataclasses import dataclass
from datetime import date, datetime, timedelta

from app.body.checkins import DUE_DAYS, CheckIn
from app.body.meals import DayTotals, Meal, Targets, daily_totals
from app.body.store import get_checkin_store, get_meal_store, get_store, get_targets_store, get_training_store
from app.body.workouts import (
    Suggestion,
    TrainingProfile,
    Workout,
    exercise_key,
    is_assisted,
    split_label,
    summarize_progress,
    summarize_splits,
    top_weight,
)
from app.platform.recommendations import review
from app.platform.schemas import Domain, Evidence, Recommendation

IDLE_DAYS = 7  # a split, or training altogether, untouched this long is flagged
STALL_SESSIONS = 3  # top set unchanged for this many sessions in a row
STALL_RECENT_DAYS = 14  # only for exercises done recently
NUTRITION_DAYS = 3  # consecutive logged days off target
LIMIT_MARGIN = 1.10  # more than 10% over a calorie, carbs or fat limit counts as over
WORKOUT_WINDOW = 200
MEAL_WINDOW = 120


def current(today: date, now: datetime) -> list[Recommendation]:
    """Recommendations from the stored records."""
    workouts = [w for w in get_store().recent(WORKOUT_WINDOW) if w.status == "finished"]
    meals = get_meal_store().recent(MEAL_WINDOW)
    checkins = get_checkin_store().recent(1)
    items = propose(workouts, meals, get_targets_store().get(), today, now, get_training_store().get())
    return items + weekly_checkin(checkins, workouts, today, now)


def propose(
    workouts: list[Workout], meals: list[Meal], targets: Targets, today: date, now: datetime, profile: TrainingProfile | None = None
) -> list[Recommendation]:
    return (
        _training_balance(workouts, today, now)
        + _progression_stalls(workouts, today, now, profile)
        + _nutrition(meals, targets, today, now)
    )


def _newest_first(workouts: list[Workout]) -> list[Workout]:
    return sorted(workouts, key=lambda w: (w.performed_on, w.created_at), reverse=True)


def _training_balance(workouts: list[Workout], today: date, now: datetime) -> list[Recommendation]:
    if not workouts:
        return []
    newest = _newest_first(workouts)
    last = newest[0]
    idle = (today - last.performed_on).days
    if idle >= IDLE_DAYS:
        return [
            review(
                Domain.BODY,
                f"body.no_workouts:{last.id}",
                f"No workouts logged for {idle} days",
                f"Your last workout was {split_label(last.body_parts)} on {last.performed_on:%d %b}.",
                f"No workout has been logged since {last.performed_on:%d %b}.",
                [Evidence(source=f"body/workouts/{last.id}", description="Most recent workout")],
                now,
            )
        ]

    sessions = Counter(split_label(w.body_parts) for w in workouts)
    recommendations = []
    for label, split in summarize_splits(workouts).items():
        if split.last_performed_on is None or sessions[label] < 2:  # one-off combinations are not routine splits
            continue
        days = (today - split.last_performed_on).days
        if days < IDLE_DAYS:
            continue
        last_of_split = next(w for w in newest if split_label(w.body_parts) == label)
        recommendations.append(
            review(
                Domain.BODY,
                f"body.training_balance:{last_of_split.id}",
                f"{label}: not trained for {days} days",
                f"Your last {label} workout was on {split.last_performed_on:%d %b}. You have trained other splits since.",
                f"{label} has been logged {sessions[label]} times recently, most recently {days} days ago.",
                [Evidence(source=f"body/workouts/{last_of_split.id}", description=f"Last {label} workout")],
                now,
            )
        )
    return recommendations


@dataclass
class _Session:
    workout: Workout
    name: str
    top_kg: float
    top_reps: int  # most reps at the top weight


def _sessions_by_exercise(workouts: list[Workout]) -> dict[str, list[_Session]]:
    """Each exercise's sessions, newest first, with the top set of each."""
    history: dict[str, list[_Session]] = {}
    for workout in _newest_first(workouts):
        seen: dict[str, _Session] = {}
        for exercise in workout.exercises:
            key = exercise_key(exercise.name)
            for s in exercise.sets:
                if s.kind == "warm-up":
                    continue
                session = seen.get(key)
                hardest = session and top_weight(exercise.name, [s.weight_kg, session.top_kg])
                if session is None or hardest == s.weight_kg != session.top_kg:
                    seen[key] = _Session(workout, exercise.name, s.weight_kg, s.reps)
                elif s.weight_kg == session.top_kg:
                    session.top_reps = max(session.top_reps, s.reps)
        for key, session in seen.items():
            history.setdefault(key, []).append(session)
    return history


def _progression_stalls(
    workouts: list[Workout], today: date, now: datetime, profile: TrainingProfile | None
) -> list[Recommendation]:
    targets = {exercise_key(p.name): p for p in summarize_progress(workouts, profile)}
    recommendations = []
    for key, history in _sessions_by_exercise(workouts).items():
        latest = history[0]
        if targets[key].suggestion != Suggestion.KEEP:
            continue
        if latest.top_kg <= 0 or (today - latest.workout.performed_on).days > STALL_RECENT_DAYS:
            continue  # bodyweight-only, or no longer done
        run = []
        for session in history:
            if session.top_kg != latest.top_kg:
                break
            run.append(session)
        if len(run) < STALL_SESSIONS or latest.top_reps > run[-1].top_reps:
            continue  # more reps at the same weight is progress
        first = run[-1]
        sets = ", ".join(f"{s.top_kg:g}x{s.top_reps}" for s in reversed(run))
        recommendations.append(
            review(
                Domain.BODY,
                f"body.progression_stall:{key}:{latest.top_kg:g}:{first.workout.id}",
                f"{latest.name}: {latest.top_kg:g} kg{' assistance' if is_assisted(latest.name) else ''} for {len(run)} sessions",
                f"Your next target at this setting is {targets[key].target_reps} reps. Review the alternatives in your plan.",
                f"Top sets in your last {len(run)} {latest.name} sessions, oldest first: {sets}.",
                [
                    Evidence(
                        source=f"body/workouts/{s.workout.id}",
                        description=f"{s.workout.performed_on:%d %b}: top set {s.top_kg:g}x{s.top_reps}",
                    )
                    for s in run
                ],
                now,
            )
        )
    return recommendations


def weekly_checkin(checkins: list[CheckIn], workouts: list[Workout], today: date, now: datetime) -> list[Recommendation]:
    """A reminder once a week to take the progress photos and log weight and waist.
    Keyed by ISO week, so dismissing it hides it until next week."""
    year, week, _ = today.isocalendar()
    key = f"body.weekly_checkin:{year}-W{week:02d}"
    summary = "Take front, side and back photos in the same light and pose, then log your weight and waist in Body."
    last = checkins[0] if checkins else None
    if last is not None:
        days = (today - last.checked_on).days
        if days < DUE_DAYS:
            return []
        evidence = Evidence(source=f"body/checkins/{last.id}", description=f"Last check-in on {last.checked_on:%d %b}")
        return [review(Domain.BODY, key, "Weekly progress check-in", summary, f"Your last check-in was {days} days ago.", [evidence], now)]
    if not workouts:
        return []  # nothing to track yet
    first = min(workouts, key=lambda w: w.performed_on)
    evidence = Evidence(source=f"body/workouts/{first.id}", description=f"Training logged since {first.performed_on:%d %b}")
    rationale = "Weekly photos and measurements show whether the training and meals are working, and when to change the loads."
    return [review(Domain.BODY, key, "Start weekly progress check-ins", summary, rationale, [evidence], now)]


def _run_before(today: date, totals: dict[date, DayTotals], off_target) -> list[DayTotals]:
    """Consecutive days ending yesterday that have meals logged and are off target, newest first."""
    run = []
    day = today - timedelta(days=1)
    while day in totals and off_target(totals[day]):
        run.append(totals[day])
        day -= timedelta(days=1)
    return run


def _nutrition(meals: list[Meal], targets: Targets, today: date, now: datetime) -> list[Recommendation]:
    totals = {t.eaten_on: t for t in daily_totals(meals, days=31)}
    protein, calories = targets.protein_g, targets.calories_kcal
    checks = []
    if protein:
        run = _run_before(today, totals, lambda t: t.protein_g < protein)
        checks.append(("protein_low", run, f"Protein under {protein:g} g for {len(run)} days", "protein", "g", lambda t: t.protein_g))
    limits = [
        ("calories_high", "Calories", "calories", "kcal", calories, lambda t: t.calories_kcal),
        ("carbs_high", "Carbs", "carbs", "g", targets.carbs_g, lambda t: t.carbs_g),
        ("fat_high", "Fat", "fat", "g", targets.fat_g, lambda t: t.fat_g),
    ]
    for name, label, what, unit, limit, value in limits:
        if limit:
            run = _run_before(today, totals, lambda t, limit=limit, value=value: value(t) > limit * LIMIT_MARGIN)
            checks.append((name, run, f"{label} over {limit:g} {unit} for {len(run)} days", what, unit, value))

    recommendations = []
    for name, run, title, what, unit, value in checks:
        if len(run) < NUTRITION_DAYS:
            continue
        days = ", ".join(f"{t.eaten_on.strftime('%d %b')}: {value(t):,.0f} {unit}" for t in reversed(run))
        recommendations.append(
            review(
                Domain.BODY,
                f"body.{name}:{run[-1].eaten_on}",  # the run's first day: one recommendation per run
                title,
                f"Daily {what} from your logged meals: {days}.",
                "Totals of the meals you logged. A day with no meals logged ends the run, so it is never counted as off target.",
                [Evidence(source=f"body/meals/{t.eaten_on}", description=f"{t.meals} meals logged") for t in run],
                now,
            )
        )
    return recommendations
