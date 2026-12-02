"""Workout records, the plain-text workout log format, and progression summaries.

The log format is shared by the dashboard and the iPhone Shortcut. One exercise
per line, sets as WEIGHTxREPS, with an optional xSETS for repeated sets:

    Bench press: 60x8x3, 65x6
    Pull-up: 0x10x3

Weight is in kilograms; 0 means bodyweight. Parsing is deterministic: no model.
"""

import re
from datetime import date

from pydantic import Field

from app.platform.schemas import Record, StrictModel

SCHEMA_VERSION = 1
MAX_EXERCISES = 30
MAX_SETS = 50

_SET = re.compile(r"^(\d+(?:\.\d+)?)\s*[x×]\s*(\d+)(?:\s*[x×]\s*(\d+))?$", re.IGNORECASE)
_FORMAT_HINT = "write each line as 'Exercise: WEIGHTxREPS, ...', e.g. 'Bench press: 60x8x3, 65x6'"


class WorkoutSet(StrictModel):
    weight_kg: float = Field(ge=0, le=1000)
    reps: int = Field(ge=1, le=1000)


class Exercise(StrictModel):
    name: str = Field(min_length=1, max_length=80)
    sets: list[WorkoutSet] = Field(min_length=1, max_length=MAX_SETS)


class WorkoutLog(StrictModel):
    """What the dashboard and the Shortcut send."""

    performed_on: date
    log: str = Field(min_length=1, max_length=4000)
    notes: str | None = Field(default=None, max_length=500)


class Workout(Record):
    performed_on: date
    exercises: list[Exercise] = Field(min_length=1, max_length=MAX_EXERCISES)
    notes: str | None = Field(default=None, max_length=500)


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


def summarize_progress(workouts: list[Workout]) -> list[ExerciseProgress]:
    """Per exercise: sessions, last session's top weight and volume, the previous
    session's top weight, and the best top weight, over the workouts given."""
    newest_first = sorted(workouts, key=lambda w: (w.performed_on, w.created_at), reverse=True)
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
