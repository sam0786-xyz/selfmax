"""Today's workout plan, from fixed rules over the user's own workouts. No model is involved.

The week follows the user's routine: Back + Biceps on Monday and Thursday, Chest + Triceps
on Tuesday and Friday, Shoulders + Legs on Wednesday and Saturday, and rest on Sunday. The
three splits are a rotation, so after a missed day the plan suggests the split after the last
one logged, not the weekday's usual one. Any group can also be planned on request.

For the day's split the plan starts from the last session of that split, so the exercises
carry on and can progress; each gets next session's weight from the double-progression
rule. An exercise whose top set has not moved for STALL_SESSIONS sessions is flagged with
a swap. A part with fewer exercises than it needs for steady growth (3 for big muscles,
2 for arms) is topped up from a short list of staples, the ones done longest ago first,
for variety. A part trained in the last RECOVERY_DAYS days is noted, so it can rest.
"""

from datetime import date

from app.body.exercises import CATALOGUE
from app.body.workouts import (
    BodyPart,
    ExerciseProgress,
    Suggestion,
    Workout,
    canonical_parts,
    exercise_key,
    split_label,
    summarize_progress,
)
from app.platform.schemas import StrictModel

_P = BodyPart
WEEK: dict[int, list[BodyPart]] = {  # 0 is Monday; Sunday (6) is rest
    0: [_P.BACK, _P.BICEPS],
    1: [_P.CHEST, _P.TRICEPS],
    2: [_P.SHOULDERS, _P.LEGS],
    3: [_P.BACK, _P.BICEPS],
    4: [_P.CHEST, _P.TRICEPS],
    5: [_P.SHOULDERS, _P.LEGS],
}
ROTATION = [WEEK[0], WEEK[1], WEEK[2]]
TARGET_EXERCISES = {_P.CHEST: 3, _P.BACK: 3, _P.SHOULDERS: 3, _P.LEGS: 3, _P.BICEPS: 2, _P.TRICEPS: 2}
# Compound lifts first, then isolation work; every name is in the exercise list.
STAPLES = {
    _P.CHEST: ["Barbell bench press", "Incline dumbbell press", "Cable crossover", "Pec deck (machine fly)"],
    _P.BACK: ["Lat pulldown", "Seated cable row", "Dumbbell row (one arm)", "Pull-up"],
    _P.SHOULDERS: ["Seated dumbbell shoulder press", "Dumbbell lateral raise", "Reverse pec deck (rear delt)", "Cable lateral raise"],
    _P.LEGS: ["Barbell back squat", "Romanian deadlift", "Leg press", "Lying leg curl", "Standing calf raise"],
    _P.BICEPS: ["EZ-bar curl", "Incline dumbbell curl", "Hammer curl"],
    _P.TRICEPS: ["Tricep pushdown (rope)", "Overhead cable tricep extension", "Skull crusher (EZ-bar)"],
}
DEFAULT_SETS = 3
REPS = "8–12"  # the double-progression range: add weight once every set reaches 12
STALL_SESSIONS = 3
RECOVERY_DAYS = 2

_PART_OF = {exercise_key(e.name): e.body_part for e in CATALOGUE}


class PlannedExercise(StrictModel):
    name: str
    body_part: BodyPart | None  # None for a name that is not in the exercise list
    sets: int
    weight_kg: float | None  # None: new to you, or bodyweight
    reps: str
    note: str


class DayPlan(StrictModel):
    date: date
    rest: bool
    body_parts: list[BodyPart]
    label: str
    done: bool  # a workout of these parts is already logged for the day
    notes: list[str]  # recovery and other things to know before starting
    exercises: list[PlannedExercise]


def _stalled(p: ExerciseProgress) -> bool:
    last = p.history[-STALL_SESSIONS:]
    if len(last) < STALL_SESSIONS or p.last_top_weight_kg <= 0:
        return False
    return len({t.weight_kg for t in last}) == 1 and last[-1].reps <= last[0].reps


def _load(p: ExerciseProgress | None) -> tuple[float | None, str]:
    if p is None:
        return None, f"New: pick a weight you can lift for {REPS} reps with good form."
    last = f"Last {p.last_performed_on:%d %b}: {p.last_top_weight_kg:g} kg × {', '.join(map(str, p.last_top_reps))}."
    if p.suggestion == Suggestion.INCREASE:
        return p.suggested_weight_kg, f"{last} Every set reached 12: go up to {p.suggested_weight_kg:g} kg."
    if p.suggestion == Suggestion.DECREASE:
        return p.suggested_weight_kg, f"{last} Too heavy for now: drop to {p.suggested_weight_kg:g} kg and build back up."
    if p.suggestion == Suggestion.KEEP:
        return p.suggested_weight_kg, f"{last} Stay at {p.suggested_weight_kg:g} kg and add reps until every set reaches 12."
    return None, f"{last} Bodyweight: aim for more reps than last time."


def suggest(day: date, workouts: list[Workout]) -> tuple[list[BodyPart], str | None]:
    """The day's split, and a note when it is not the weekday's usual one. Sunday is rest. A split
    already logged today stays; otherwise the split after the last one logged comes next."""
    usual = WEEK.get(day.weekday(), [])
    if not usual:
        return [], None
    labels = [split_label(parts) for parts in ROTATION]
    logged = sorted((w for w in workouts if w.performed_on <= day and split_label(w.body_parts) in labels),
                    key=lambda w: (w.performed_on, w.created_at))
    if not logged:
        return usual, None
    last = logged[-1]
    index = labels.index(split_label(last.body_parts))
    parts = ROTATION[index] if last.performed_on == day else ROTATION[(index + 1) % len(ROTATION)]
    if parts == usual or last.performed_on == day:
        return parts, None
    return parts, (f"Usually {split_label(usual)} on {day:%A}, but your last session was {labels[index]} "
                   f"on {last.performed_on:%a %d %b}, so {split_label(parts)} is next.")


def plan_for(day: date, workouts: list[Workout], parts: list[BodyPart] | None = None) -> DayPlan:
    """The plan for the given parts, or, without them, for the suggested split."""
    notes: list[str] = []
    if parts is None:
        parts, why = suggest(day, workouts)
        notes += [why] if why else []
    parts = [p for p in canonical_parts(parts) if p != _P.CARDIO]
    label = split_label(parts) if parts else "Rest day"
    done = any(w.performed_on == day and set(w.body_parts) & set(parts) for w in workouts)
    if not parts:
        rest = ["Rest and recover: growth happens between sessions."]
        return DayPlan(date=day, rest=True, body_parts=[], label=label, done=done, notes=rest, exercises=[])

    before = sorted((w for w in workouts if w.performed_on < day), key=lambda w: (w.performed_on, w.created_at), reverse=True)
    progress = {exercise_key(p.name): p for p in summarize_progress(before)}
    last = next((w for w in before if split_label(w.body_parts) == label), None)

    for part in parts:
        recent = next((w for w in before if part in w.body_parts and (day - w.performed_on).days <= RECOVERY_DAYS), None)
        if recent:
            notes.append(f"{part.value.capitalize()} was trained on {recent.performed_on:%a %d %b}: go lighter on it today, or rest it.")

    planned: list[PlannedExercise] = []
    names = set()

    def add(name: str, part: BodyPart | None, sets: int, extra: str = "") -> None:
        p = progress.get(exercise_key(name))
        weight, note = _load(p)
        if p is not None and _stalled(p):
            swap = next((s for s in STAPLES.get(part, []) if exercise_key(s) not in names and exercise_key(s) != exercise_key(name)), None)
            note += f" Stuck at {p.last_top_weight_kg:g} kg for {STALL_SESSIONS} sessions: take a lighter week"
            note += f", or swap for {swap}." if swap else "."
        planned.append(PlannedExercise(name=name, body_part=part, sets=sets, weight_kg=weight, reps=REPS, note=f"{extra}{note}"))
        names.add(exercise_key(name))

    carried = [e for e in (last.exercises if last else []) if e.sets]
    for part in parts:
        for exercise in carried:
            if _PART_OF.get(exercise_key(exercise.name)) == part and exercise_key(exercise.name) not in names:
                add(exercise.name, part, min(max(len(exercise.sets), 2), 5))
        # Top up from the staples, those done longest ago (or never) first.
        spare = [s for s in STAPLES.get(part, []) if exercise_key(s) not in names]
        spare.sort(key=lambda s: progress[exercise_key(s)].last_performed_on if exercise_key(s) in progress else date.min)
        while sum(1 for e in planned if e.body_part == part) < TARGET_EXERCISES.get(part, 0) and spare:
            add(spare.pop(0), part, DEFAULT_SETS, "Added for balance. ")
    for exercise in carried:  # names not in the list, kept from last time
        if exercise_key(exercise.name) not in _PART_OF and exercise_key(exercise.name) not in names:
            add(exercise.name, None, min(max(len(exercise.sets), 2), 5))

    if last is None:
        notes.append(f"First {label} plan: it starts from staples and adapts once you log it.")
    elif (day - last.performed_on).days > 7:
        notes.append(f"Last {label} was {(day - last.performed_on).days} days ago: start a little lighter.")
    return DayPlan(date=day, rest=False, body_parts=parts, label=label, done=done, notes=notes, exercises=planned)

