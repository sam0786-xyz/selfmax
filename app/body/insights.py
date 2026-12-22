"""What your workouts add up to: the summary when one is finished, and weekly sets per muscle.
Fixed rules over the user's own workouts. No model is involved."""

from datetime import date, timedelta

from app.body.plan import PART_OF, SLOT_OF, SLOTS, TOP_REPS
from app.body.workouts import (
    BodyPart,
    Suggestion,
    Workout,
    WorkoutSet,
    exercise_key,
    is_assisted,
    split_label,
    summarize_progress,
)
from app.platform.schemas import StrictModel


class Best(StrictModel):
    """An exercise's hardest set so far: more weight (or less assistance), or more reps at it."""

    name: str
    assisted: bool
    set: WorkoutSet
    previous: WorkoutSet


class NextTarget(StrictModel):
    name: str
    assisted: bool
    weight_kg: float
    reps: str  # a range at a new weight, or the reps to beat at the same one


class WorkoutSummary(StrictModel):
    label: str
    performed_on: date
    exercises: int
    sets: int
    minutes: float  # cardio
    volume_kg: float  # weight x reps, leaving out assistance, which is not weight lifted
    previous_on: date | None  # the last workout of the same split
    previous_volume_kg: float | None
    bests: list[Best]
    next: list[NextTarget]


def _volume(workout: Workout) -> float:
    return sum(s.weight_kg * s.reps for e in workout.exercises if not is_assisted(e.name) for s in e.sets)


def _hardest(name: str, sets: list[WorkoutSet]) -> WorkoutSet:
    return max(sets, key=lambda s: _hardness(name, s))


def _hardness(name: str, s: WorkoutSet) -> tuple[float, int]:
    return (-s.weight_kg if is_assisted(name) else s.weight_kg), s.reps


def _sets_by_exercise(workouts: list[Workout]) -> dict[str, list[WorkoutSet]]:
    sets: dict[str, list[WorkoutSet]] = {}
    for workout in workouts:
        for e in workout.exercises:
            if e.sets:
                sets.setdefault(exercise_key(e.name), []).extend(e.sets)
    return sets


def summarize_workout(workout: Workout, workouts: list[Workout]) -> WorkoutSummary:
    """Compared with the workouts before it. An exercise's first session is not a best."""
    when = (workout.performed_on, workout.created_at)
    earlier = [w for w in workouts if w.id != workout.id and (w.performed_on, w.created_at) < when]
    label = split_label(workout.body_parts)
    last = max((w for w in earlier if split_label(w.body_parts) == label), key=lambda w: (w.performed_on, w.created_at), default=None)

    before = _sets_by_exercise(earlier)
    bests, targets = [], []
    for p in summarize_progress([workout]):
        key = exercise_key(p.name)
        top = _hardest(p.name, _sets_by_exercise([workout])[key])
        if key in before:
            previous = _hardest(p.name, before[key])
            if _hardness(p.name, top) > _hardness(p.name, previous):
                bests.append(Best(name=p.name, assisted=p.assisted, set=top, previous=previous))
        moved = p.suggestion in (Suggestion.INCREASE, Suggestion.DECREASE)
        targets.append(NextTarget(
            name=p.name,
            assisted=p.assisted,
            weight_kg=p.suggested_weight_kg if moved else p.last_top_weight_kg,
            reps=TOP_REPS if moved else f"{top.reps + 1}+",
        ))
    return WorkoutSummary(
        label=label,
        performed_on=workout.performed_on,
        exercises=len(workout.exercises),
        sets=sum(len(e.sets) for e in workout.exercises),
        minutes=sum(e.minutes or 0 for e in workout.exercises),
        volume_kg=_volume(workout),
        previous_on=last.performed_on if last else None,
        previous_volume_kg=_volume(last) if last else None,
        bests=bests,
        next=targets,
    )


# Weekly hard sets that build most muscles well; fewer still work, with less growth.
SETS_LOW, SETS_HIGH = 10, 20
WEEK_DAYS = 7

# Legs are several muscles, so they are counted apart. Exercises in a leg slot follow the slot.
_LEG_SLOTS = {"hamstrings": "Hamstrings", "calves": "Calves"}
_LEG_OTHERS = {
    "goblet squat": "Quads", "walking lunge": "Quads", "dumbbell lunge": "Quads", "bulgarian split squat": "Quads", "step-up": "Quads",
    "hip thrust": "Glutes", "glute kickback machine": "Glutes", "hip abduction machine": "Glutes",
}
MUSCLES = ["Chest", "Back", "Shoulders", "Biceps", "Triceps", "Quads", "Hamstrings", "Calves"]


class MuscleSets(StrictModel):
    muscle: str
    sets: int


class WeeklySets(StrictModel):
    low: int = SETS_LOW
    high: int = SETS_HIGH
    muscles: list[MuscleSets]
    uncounted: int  # sets of exercises that belong to no muscle above, such as names you typed


def muscle_of(name: str) -> str | None:
    key = exercise_key(name)
    if key in SLOT_OF:
        part, index = SLOT_OF[key]
        return _LEG_SLOTS.get(SLOTS[part][index][0], "Quads") if part == BodyPart.LEGS else part.value.capitalize()
    part = PART_OF.get(key)
    return _LEG_OTHERS.get(key) if part in (None, BodyPart.LEGS) else part.value.capitalize()


def weekly_sets(day: date, workouts: list[Workout]) -> WeeklySets:
    """Direct sets per muscle over the last 7 days, so it means the same on a Monday as on a Saturday."""
    counts: dict[str | None, int] = {}
    for w in workouts:
        if day - timedelta(days=WEEK_DAYS) < w.performed_on <= day:
            for e in w.exercises:
                counts[muscle_of(e.name)] = counts.get(muscle_of(e.name), 0) + len(e.sets)
    return WeeklySets(
        muscles=[MuscleSets(muscle=m, sets=counts.get(m, 0)) for m in MUSCLES],
        uncounted=sum(n for m, n in counts.items() if m not in MUSCLES),
    )
