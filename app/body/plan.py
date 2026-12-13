"""Today's workout plan, from fixed rules over the user's own workouts. No model is involved.

The week follows the user's routine: Back + Biceps on Monday and Thursday, Chest + Triceps
on Tuesday and Friday, Shoulders + Legs on Wednesday and Saturday, and rest on Sunday. The
three splits are a rotation, so after a missed day the plan suggests the split after the last
one logged, not the weekday's usual one. Any group can also be planned on request.

Exercises: each muscle has a few slots for an aesthetic physique, such as upper chest, a flat
press and a fly for chest, or a vertical pull for width and a row for thickness for back. The
plan carries on the exercises of the last session of the split, then fills any slot they leave
open with the option you have done most recently (so lifts stay the same from week to week and
can progress), or the first option. An exercise whose top set has not moved for STALL_SESSIONS
sessions is flagged with a swap from its slot. A part trained in the last RECOVERY_DAYS days is
noted, so it can rest.

Sets: lighter build-up sets lead to one top set at next session's weight from the
double-progression rule (8-12 reps, close to failure). When last session's top set fell under
8 reps or faded across sets, the last set becomes a lighter back-off set instead, so the third
set is lower: first lighter, second the top, third the back-off. Set structure matters less
for growth than effort and total work, so this is about getting the top set in fresh and safe.
"""

import math
from datetime import date
from typing import Literal

from app.body.exercises import CATALOGUE
from app.body.workouts import (
    ASSIST_STEP_KG,
    LOW_REPS,
    STEP_KG,
    TARGET_REPS,
    BodyPart,
    ExerciseProgress,
    Suggestion,
    Workout,
    canonical_parts,
    exercise_key,
    is_assisted,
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

# Each slot: what it covers, and the exercises that fill it, the usual first choice first.
# Every name is in the exercise list.
SLOTS: dict[BodyPart, list[tuple[str, list[str]]]] = {
    _P.CHEST: [
        ("upper chest", ["Incline dumbbell press", "Incline barbell bench press", "Incline chest press machine",
                         "Smith machine incline press"]),
        ("a flat press", ["Barbell bench press", "Dumbbell bench press", "Chest press machine", "Smith machine bench press"]),
        ("a chest fly", ["Cable crossover", "Pec deck (machine fly)", "Low-to-high cable fly", "Dumbbell fly"]),
    ],
    _P.BACK: [
        ("a vertical pull for width", ["Lat pulldown", "Pull-up", "Assisted pull-up machine", "Close-grip lat pulldown", "Chin-up"]),
        ("a row for thickness", ["Seated cable row", "Chest-supported row machine", "T-bar row", "Barbell row", "Seated row machine"]),
        ("a one-arm row or lat isolation", ["Dumbbell row (one arm)", "Straight-arm cable pulldown"]),
    ],
    _P.SHOULDERS: [
        ("an overhead press", ["Seated dumbbell shoulder press", "Shoulder press machine", "Barbell overhead press", "Arnold press"]),
        ("side delts", ["Dumbbell lateral raise", "Cable lateral raise", "Lateral raise machine"]),
        ("rear delts", ["Reverse pec deck (rear delt)", "Face pull", "Bent-over dumbbell rear delt fly"]),
    ],
    _P.LEGS: [
        ("a squat pattern for quads", ["Barbell back squat", "Hack squat machine", "Leg press", "Smith machine squat", "Front squat"]),
        ("hamstrings", ["Romanian deadlift", "Lying leg curl", "Seated leg curl"]),
        ("quad isolation", ["Leg extension"]),
        ("calves", ["Standing calf raise", "Seated calf raise", "Leg press calf raise"]),
    ],
    _P.BICEPS: [
        ("a heavy curl", ["EZ-bar curl", "Barbell curl", "Dumbbell curl", "Preacher curl (EZ-bar)", "Preacher curl machine",
                          "Cable curl"]),
        ("a stretched or hammer curl", ["Incline dumbbell curl", "Hammer curl", "Rope hammer curl"]),
    ],
    _P.TRICEPS: [
        ("a pushdown", ["Tricep pushdown (rope)", "Tricep pushdown (bar)", "Tricep extension machine"]),
        ("an overhead extension for the long head",
         ["Overhead cable tricep extension", "Overhead dumbbell extension", "Skull crusher (EZ-bar)"]),
    ],
}
DEFAULT_SETS = 3
TOP_REPS = f"8–{TARGET_REPS}"  # the top set's range: add weight once it reaches the top
BUILD_UP = {1: [(0.9, "10")], 2: [(0.8, "12"), (0.9, "10")]}  # share of the top weight, and reps
BACK_OFF = (0.85, "10–15")
FADE_REPS = 3  # reps lost across sets at the top weight that count as fading
STALL_SESSIONS = 3
RECOVERY_DAYS = 2

_PART_OF = {exercise_key(e.name): e.body_part for e in CATALOGUE}
_SLOT_OF = {exercise_key(name): (part, i) for part, slots in SLOTS.items() for i, (_, names) in enumerate(slots) for name in names}


class PlannedSet(StrictModel):
    kind: Literal["build-up", "top", "back-off"]
    weight_kg: float | None  # None: new to you; on an assisted machine, the assistance
    reps: str


class PlannedExercise(StrictModel):
    name: str
    body_part: BodyPart | None  # None for a name that is not in the exercise list
    assisted: bool
    weight_kg: float | None  # the top set's weight; None when new to you
    sets: list[PlannedSet]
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


def _faded(p: ExerciseProgress | None) -> bool:
    """The top set fell under 8 reps, or lost FADE_REPS reps across sets: time for a back-off set."""
    if p is None or p.last_top_weight_kg <= 0 or not p.last_top_reps:
        return False
    reps = p.last_top_reps
    return min(reps) < LOW_REPS + 2 or reps[0] - min(reps) >= FADE_REPS


def _kg(weight: float, assisted: bool) -> str:
    return f"{weight:g} kg{' assistance' if assisted else ''}"


def _load(p: ExerciseProgress | None) -> tuple[float | None, str]:
    """The top set's weight for next session, and why."""
    if p is None:
        return None, f"New: pick a top-set weight you can lift {TOP_REPS} times with good form, and build up to it."
    a = p.assisted
    last = f"Last {p.last_performed_on:%d %b}: {_kg(p.last_top_weight_kg, a)} × {', '.join(map(str, p.last_top_reps))}."
    if p.suggestion is None:
        return 0, f"{last} {'No assistance left' if a else 'Bodyweight'}: aim for more reps than last time."
    w = _kg(p.suggested_weight_kg, a)
    if p.suggestion == Suggestion.INCREASE:
        return p.suggested_weight_kg, f"{last} Your top set reached {TARGET_REPS}: {'drop' if a else 'go up'} to {w}."
    if p.suggestion == Suggestion.DECREASE:
        return p.suggested_weight_kg, f"{last} {'Too hard' if a else 'Too heavy'} for now: use {w} and build back up."
    return p.suggested_weight_kg, f"{last} Stay at {w} and add reps until the top set reaches {TARGET_REPS}."


def _lighter(top: float | None, share: float, assisted: bool) -> float | None:
    """A build-up or back-off weight: a share of the top weight, or on an assisted machine more help."""
    if top is None or top <= 0:
        return top
    if assisted:
        return math.ceil(top * (2 - share) / ASSIST_STEP_KG) * ASSIST_STEP_KG
    return min(top, max(STEP_KG, math.floor(top * share / STEP_KG) * STEP_KG))


def _sets(count: int, top: float | None, assisted: bool, back_off: bool) -> list[PlannedSet]:
    """Build-up sets into the top set; with a back-off, the top set comes earlier and the last set is lighter."""
    build_ups = min(count - 1 - back_off, 2)
    tops = count - build_ups - back_off
    sets = [PlannedSet(kind="build-up", weight_kg=_lighter(top, share, assisted), reps=reps) for share, reps in BUILD_UP.get(build_ups, [])]
    sets += [PlannedSet(kind="top", weight_kg=top, reps=TOP_REPS) for _ in range(tops)]
    if back_off:
        sets.append(PlannedSet(kind="back-off", weight_kg=_lighter(top, BACK_OFF[0], assisted), reps=BACK_OFF[1]))
    return sets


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

    def add(name: str, part: BodyPart | None, count: int, why: str = "") -> None:
        p = progress.get(exercise_key(name))
        top, note = _load(p)
        back_off = _faded(p)
        if back_off:
            note += " It faded last time, so after the top set finish with a lighter back-off set."
        if p is not None and _stalled(p):
            slot = _SLOT_OF.get(exercise_key(name))
            options = SLOTS[slot[0]][slot[1]][1] if slot else []
            swap = next((o for o in options if exercise_key(o) not in taken() and exercise_key(o) != exercise_key(name)), None)
            note += f" Stuck at {_kg(p.last_top_weight_kg, p.assisted)} for {STALL_SESSIONS} sessions: take a lighter week"
            note += f", or swap for {swap}." if swap else "."
        assisted = is_assisted(name)
        sets = _sets(min(max(count, 2), 5), top, assisted, back_off)
        planned.append(PlannedExercise(name=name, body_part=part, assisted=assisted, weight_kg=top, sets=sets, note=f"{why}{note}"))

    def taken() -> set[str]:
        return {exercise_key(e.name) for e in planned}

    carried = [e for e in (last.exercises if last else []) if e.sets]
    for part in parts:
        for exercise in carried:
            if _PART_OF.get(exercise_key(exercise.name)) == part and exercise_key(exercise.name) not in taken():
                add(exercise.name, part, len(exercise.sets))
        covered = {_SLOT_OF.get(key) for key in taken()}
        for index, (covers, options) in enumerate(SLOTS.get(part, [])):
            if (part, index) in covered:
                continue
            done_before = [o for o in options if exercise_key(o) in progress]
            pick = max(done_before, key=lambda o: progress[exercise_key(o)].last_performed_on) if done_before else options[0]
            add(pick, part, DEFAULT_SETS, f"Added for {covers}. ")
    for exercise in carried:  # names not in the list, kept from last time
        if exercise_key(exercise.name) not in _PART_OF and exercise_key(exercise.name) not in taken():
            add(exercise.name, None, len(exercise.sets))

    if last is None:
        notes.append(f"First {label} plan: it starts from the usual exercises and adapts once you log it.")
    elif (day - last.performed_on).days > 7:
        notes.append(f"Last {label} was {(day - last.performed_on).days} days ago: start a little lighter.")
    return DayPlan(date=day, rest=False, body_parts=parts, label=label, done=done, notes=notes, exercises=planned)
