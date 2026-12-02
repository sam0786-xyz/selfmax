"""Workout records, the plain-text workout log format, and progression summaries.

The log format is shared by the dashboard and the iPhone Shortcut. One exercise
per line, sets as WEIGHTxREPS, with an optional xSETS for repeated sets:

    Bench press: 60x8x3, 65x6
    Pull-up: 0x10x3

Weight is in kilograms; 0 means bodyweight. Parsing is deterministic: no model.

Each workout is also tagged with the body parts it trained. A split, such as
Back + Biceps, is just that set of parts; there is no separate split record.
"""

import re
from datetime import date
from enum import StrEnum
from typing import Annotated

from pydantic import AfterValidator, Field

from app.platform.schemas import Record, StrictModel

SCHEMA_VERSION = 1
MAX_EXERCISES = 30
MAX_SETS = 50

_SET = re.compile(r"^(\d+(?:\.\d+)?)\s*[x×]\s*(\d+)(?:\s*[x×]\s*(\d+))?$", re.IGNORECASE)


class BodyPart(StrEnum):
    CHEST = "chest"
    BACK = "back"
    SHOULDERS = "shoulders"
    BICEPS = "biceps"
    TRICEPS = "triceps"
    LEGS = "legs"
    CORE = "core"


# Always offered, even before they have been logged.
DEFAULT_SPLITS = [
    (BodyPart.CHEST, BodyPart.TRICEPS),
    (BodyPart.BACK, BodyPart.BICEPS),
    (BodyPart.SHOULDERS, BodyPart.LEGS),
]

_PART_ORDER = list(BodyPart)
_FORMAT_HINT = "write each line as 'Exercise: WEIGHTxREPS, ...', e.g. 'Bench press: 60x8x3, 65x6'"


class WorkoutSet(StrictModel):
    weight_kg: float = Field(ge=0, le=1000)
    reps: int = Field(ge=1, le=1000)


class Exercise(StrictModel):
    name: str = Field(min_length=1, max_length=80)
    sets: list[WorkoutSet] = Field(min_length=1, max_length=MAX_SETS)


def canonical_parts(parts: list[BodyPart]) -> list[BodyPart]:
    """Deduplicated, in BodyPart order, so a split has one spelling."""
    return sorted(set(parts), key=_PART_ORDER.index)


def split_label(parts: list[BodyPart]) -> str:
    return " + ".join(part.value.capitalize() for part in canonical_parts(parts))


BodyParts = Annotated[list[BodyPart], Field(min_length=1, max_length=len(BodyPart)), AfterValidator(canonical_parts)]


class WorkoutLog(StrictModel):
    """What the dashboard and the Shortcut send."""

    performed_on: date
    body_parts: BodyParts
    log: str = Field(min_length=1, max_length=4000)
    notes: str | None = Field(default=None, max_length=500)


class Workout(Record):
    performed_on: date
    body_parts: BodyParts
    exercises: list[Exercise] = Field(min_length=1, max_length=MAX_EXERCISES)
    notes: str | None = Field(default=None, max_length=500)


class Split(StrictModel):
    body_parts: list[BodyPart]
    last_performed_on: date | None
    log: str  # the last workout of this split in log format, to start from; empty if never logged


class ExerciseProgress(StrictModel):
    name: str
    sessions: int
    last_performed_on: date
    last_top_weight_kg: float
    last_volume_kg: float  # sum of weight x reps in the last session
    previous_top_weight_kg: float | None  # top weight in the session before the last
    best_top_weight_kg: float


def exercise_key(name: str) -> str:
    """Names match case-insensitively, ignoring extra spaces."""
    return " ".join(name.lower().split())


def parse_log(text: str) -> list[Exercise]:
    """Parse a workout log. Raises ValueError naming the first bad line."""
    exercises = []
    for number, line in enumerate(text.splitlines(), start=1):
        if not line.strip():
            continue
        name, separator, sets_text = line.partition(":")
        name = " ".join(name.split())
        if not separator or not name or len(name) > 80:
            raise ValueError(f"Line {number}: {_FORMAT_HINT}.")
        sets = []
        for token in sets_text.split(","):
            match = _SET.match(token.strip())
            if not match:
                raise ValueError(f"Line {number}: {_FORMAT_HINT}.")
            weight, reps, repeat = float(match[1]), int(match[2]), int(match[3] or 1)
            if not (0 <= weight <= 1000 and 1 <= reps <= 1000 and 1 <= repeat <= MAX_SETS):
                raise ValueError(f"Line {number}: weight must be 0-1000 kg, reps 1-1000, and sets 1-{MAX_SETS}.")
            sets.extend(WorkoutSet(weight_kg=weight, reps=reps) for _ in range(repeat))
        if len(sets) > MAX_SETS:
            raise ValueError(f"Line {number}: at most {MAX_SETS} sets per exercise.")
        exercises.append(Exercise(name=name, sets=sets))
    if not exercises:
        raise ValueError(f"The log is empty: {_FORMAT_HINT}.")
    if len(exercises) > MAX_EXERCISES:
        raise ValueError(f"At most {MAX_EXERCISES} exercises per workout.")
    return exercises


def format_log(exercises: list[Exercise]) -> str:
    """The inverse of parse_log: consecutive identical sets are written once with xSETS."""
    lines = []
    for exercise in exercises:
        groups: list[list] = []
        for s in exercise.sets:
            if groups and groups[-1][0] == s:
                groups[-1][1] += 1
            else:
                groups.append([s, 1])
        sets = ", ".join(f"{s.weight_kg:g}x{s.reps}" + (f"x{count}" if count > 1 else "") for s, count in groups)
        lines.append(f"{exercise.name}: {sets}")
    return "\n".join(lines)


def _newest_first(workouts: list[Workout]) -> list[Workout]:
    return sorted(workouts, key=lambda w: (w.performed_on, w.created_at), reverse=True)


def summarize_splits(workouts: list[Workout]) -> dict[str, Split]:
    """Splits keyed by label: the most recently trained first, then default splits
    not yet logged. Each carries its last workout's log to start from."""
    splits: dict[str, Split] = {}
    for workout in _newest_first(workouts):
        label = split_label(workout.body_parts)
        if label not in splits:
            splits[label] = Split(body_parts=workout.body_parts, last_performed_on=workout.performed_on, log=format_log(workout.exercises))
    for parts in DEFAULT_SPLITS:
        splits.setdefault(split_label(list(parts)), Split(body_parts=list(parts), last_performed_on=None, log=""))
    return splits


def summarize_progress(workouts: list[Workout]) -> list[ExerciseProgress]:
    """Per exercise: sessions, last session's top weight and volume, the previous
    session's top weight, and the best top weight, over the workouts given."""
    newest_first = _newest_first(workouts)
    sessions: dict[str, list[tuple[Workout, list[WorkoutSet]]]] = {}
    for workout in newest_first:
        sets_by_key: dict[str, list[WorkoutSet]] = {}
        for exercise in workout.exercises:
            sets_by_key.setdefault(exercise_key(exercise.name), []).extend(exercise.sets)
        for key, sets in sets_by_key.items():
            sessions.setdefault(key, []).append((workout, sets))

    summaries = []
    for key, history in sessions.items():
        last_workout, last_sets = history[0]
        tops = [max(s.weight_kg for s in sets) for _, sets in history]
        name = next(e.name for e in last_workout.exercises if exercise_key(e.name) == key)
        summaries.append(
            ExerciseProgress(
                name=name,
                sessions=len(history),
                last_performed_on=last_workout.performed_on,
                last_top_weight_kg=tops[0],
                last_volume_kg=sum(s.weight_kg * s.reps for s in last_sets),
                previous_top_weight_kg=tops[1] if len(tops) > 1 else None,
                best_top_weight_kg=max(tops),
            )
        )
    return sorted(summaries, key=lambda p: (-p.last_performed_on.toordinal(), exercise_key(p.name)))
