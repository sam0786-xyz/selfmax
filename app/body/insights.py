"""What your workouts add up to: the summary when one is finished, and weekly sets per muscle.
Fixed rules over the user's own workouts. No model is involved."""

from datetime import date, timedelta

from app.body.plan import PART_OF, ROTATION, SLOT_OF, SLOTS, plan_for
from app.body.workouts import (
    BodyPart,
    TrainingProfile,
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
    return sum(s.weight_kg * s.reps for e in workout.exercises if not is_assisted(e.name) for s in e.sets if s.kind != "warm-up")


def _hardest(name: str, sets: list[WorkoutSet]) -> WorkoutSet:
    return max(sets, key=lambda s: _hardness(name, s))


def _hardness(name: str, s: WorkoutSet) -> tuple[float, int]:
    return (-s.weight_kg if is_assisted(name) else s.weight_kg), s.reps


def _sets_by_exercise(workouts: list[Workout]) -> dict[str, list[WorkoutSet]]:
    sets: dict[str, list[WorkoutSet]] = {}
    for workout in workouts:
        for e in workout.exercises:
            working = [s for s in e.sets if s.kind != "warm-up"]
            if working:
                sets.setdefault(exercise_key(e.name), []).extend(working)
    return sets


def summarize_workout(workout: Workout, workouts: list[Workout], profile: TrainingProfile | None = None) -> WorkoutSummary:
    """Compared with the workouts before it. An exercise's first session is not a best."""
    when = (workout.performed_on, workout.created_at)
    earlier = [w for w in workouts if w.id != workout.id and (w.performed_on, w.created_at) < when]
    label = split_label(workout.body_parts)
    comparable = (w for w in earlier if split_label(w.body_parts) == label and not w.partial and w.session.short == workout.session.short)
    last = max(comparable, key=lambda w: (w.performed_on, w.created_at), default=None)

    before = _sets_by_exercise(earlier)
    bests, targets = [], []
    for p in summarize_progress([workout], profile):
        key = exercise_key(p.name)
        top = _hardest(p.name, _sets_by_exercise([workout])[key])
        if key in before:
            previous = _hardest(p.name, before[key])
            if _hardness(p.name, top) > _hardness(p.name, previous):
                bests.append(Best(name=p.name, assisted=p.assisted, set=top, previous=previous))
        targets.append(NextTarget(
            name=p.name,
            assisted=p.assisted,
            weight_kg=p.suggested_weight_kg if p.suggested_weight_kg is not None else p.last_top_weight_kg,
            reps=p.target_reps,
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
                counts[muscle_of(e.name)] = counts.get(muscle_of(e.name), 0) + sum(s.kind != "warm-up" for s in e.sets)
    return WeeklySets(
        muscles=[MuscleSets(muscle=m, sets=counts.get(m, 0)) for m in MUSCLES],
        uncounted=sum(n for m, n in counts.items() if m not in MUSCLES),
    )


def training_week(day: date, workouts: list[Workout], profile: TrainingProfile) -> dict:
    """Direct working sets versus one scheduled week, with no generic minimum."""
    counts = dict.fromkeys([*MUSCLES, "Glutes", "Core"], 0)
    targets = counts.copy()
    unknown = 0
    for w in workouts:
        if day - timedelta(days=7) < w.performed_on <= day:
            for e in w.exercises:
                muscle = muscle_of(e.name)
                n = sum(s.kind != "warm-up" for s in e.sets)
                if muscle in counts:
                    counts[muscle] += n
                else:
                    unknown += n
    for index, parts in enumerate(ROTATION):
        times = len(profile.days[index::len(ROTATION)])
        if not times:
            continue
        for exercise in plan_for(day + timedelta(days=1), workouts, parts, profile).exercises:
            muscle = muscle_of(exercise.name)
            if muscle in targets:
                targets[muscle] += times * len(exercise.sets)
    return {"muscles": [{"muscle": m, "sets": n, "target": targets[m]} for m, n in counts.items()], "uncounted": unknown}
