"""Workout records, the plain-text workout log format, and progression summaries.

The plain-text log format is what the iPhone Shortcut sends (the dashboard sends
exercises as structured sets). One exercise per line, sets as WEIGHTxREPS, with
an optional xSETS for repeated sets; cardio as minutes and, optionally, km, or as
segments of minutes at a speed and incline (a treadmill session that changes them):

    Bench press: 60x8x3, 65x6
    Pull-up: 0x10x3
    Treadmill: 20 min, 3 km
    Treadmill: 5 min @ 5 km/h 0%, 20 min @ 5 km/h 12%, 5 min @ 6.5 km/h 2%

Weight is in kilograms; 0 means bodyweight. On an assisted machine the weight is the
assistance, so less is harder. Parsing is deterministic: no model.

Each workout is also tagged with the body parts it trained. A split, such as
Back + Biceps, is just that set of parts; there is no separate split record.
"""

import math
import re
from datetime import date
from enum import StrEnum
from typing import Annotated, Literal, Self

from pydantic import AfterValidator, Field, model_validator

from app.platform.schemas import Record, StrictModel

SCHEMA_VERSION = 1
MAX_EXERCISES = 30
MAX_SETS = 50

_SET = re.compile(r"^(\d+(?:\.\d+)?)\s*[x×]\s*(\d+)(?:\s*[x×]\s*(\d+))?$", re.IGNORECASE)
_CARDIO = re.compile(r"^(\d+(?:\.\d+)?)\s*(min|km)$", re.IGNORECASE)
_SEGMENT = re.compile(
    r"^(\d+(?:\.\d+)?)\s*min\s*@\s*(?:(\d+(?:\.\d+)?)\s*km/h)?\s*(?:(\d+(?:\.\d+)?)\s*%)?$", re.IGNORECASE
)
MAX_SEGMENTS = 20


class BodyPart(StrEnum):
    CHEST = "chest"
    BACK = "back"
    SHOULDERS = "shoulders"
    BICEPS = "biceps"
    TRICEPS = "triceps"
    LEGS = "legs"
    CORE = "core"
    CARDIO = "cardio"


# Always offered, even before they have been logged.
DEFAULT_SPLITS = [
    (BodyPart.CHEST, BodyPart.TRICEPS),
    (BodyPart.BACK, BodyPart.BICEPS),
    (BodyPart.SHOULDERS, BodyPart.LEGS),
]

_PART_ORDER = list(BodyPart)
_FORMAT_HINT = "write each line as 'Exercise: WEIGHTxREPS, ...', e.g. 'Bench press: 60x8x3, 65x6', or 'Treadmill: 20 min, 3 km'"


class LiftSettings(StrictModel):
    step: float = Field(default=2.5, gt=0, le=100)
    low: int = Field(default=8, ge=1, le=100)
    high: int = Field(default=12, ge=1, le=100)
    rest: int = Field(default=120, ge=15, le=600)
    setup: str = Field(default="", max_length=200)
    per_hand: bool = False
    preference: Literal["normal", "prefer", "exclude"] = "normal"

    @model_validator(mode="after")
    def valid_range(self) -> Self:
        if self.low > self.high:
            raise ValueError("Minimum reps cannot exceed maximum reps.")
        return self


class TrainingProfile(StrictModel):
    days: list[Annotated[int, Field(ge=0, le=6)]] = Field(default_factory=lambda: list(range(6)), min_length=1, max_length=7)
    minutes: int = Field(default=60, ge=15, le=180)
    goal: Literal["Muscle growth", "Strength", "Consistency"] = "Muscle growth"
    experience: Literal["New", "Regular", "Experienced"] = "Regular"
    lifts: dict[Annotated[str, Field(min_length=1, max_length=80)], LiftSettings] = Field(default_factory=dict, max_length=200)

    def rep_range(self, key: str) -> tuple[int, int]:
        if pref := self.lifts.get(key):
            return pref.low, pref.high
        return (5, 8) if self.goal == "Strength" else (8, TARGET_REPS)

    @model_validator(mode="after")
    def distinct_days(self) -> Self:
        self.days = sorted(set(self.days))
        return self


class Session(StrictModel):
    short: bool = False
    planned_sets: int = Field(default=0, ge=0, le=1500)
    duration_seconds: int = Field(default=0, ge=0)
    energy: Literal["Low", "Normal", "High"] | None = None
    sleep_hours: float | None = Field(default=None, ge=0, le=24)
    sore: bool = False


class WorkoutSet(StrictModel):
    kind: Literal["warm-up", "build-up", "top", "back-off", "working"] | None = Field(default=None, exclude_if=lambda v: v is None)
    weight_kg: float = Field(ge=0, le=1000)
    reps: int = Field(ge=1, le=1000)


class CardioSegment(StrictModel):
    """A stretch of cardio at one setting, such as 20 minutes walking at 5 km/h on a 12% incline."""

    minutes: float = Field(gt=0, le=600)
    speed_kmh: float | None = Field(default=None, gt=0, le=30)
    incline_pct: float | None = Field(default=None, ge=0, le=40)


class Exercise(StrictModel):
    """Strength: one or more sets. Cardio: minutes, and optionally distance, with no sets; or
    segments, from which the total minutes and (when every segment has a speed) the distance follow."""

    name: str = Field(min_length=1, max_length=80)
    effort: Literal["Easy", "Hard", "Max"] | None = None
    sets: list[WorkoutSet] = Field(default_factory=list, max_length=MAX_SETS)
    minutes: float | None = Field(default=None, gt=0, le=600)
    distance_km: float | None = Field(default=None, gt=0, le=300)
    segments: list[CardioSegment] = Field(default_factory=list, max_length=MAX_SEGMENTS)

    @model_validator(mode="before")
    @classmethod
    def totals_from_segments(cls, data):
        if isinstance(data, dict) and data.get("segments"):
            segments = [CardioSegment.model_validate(s) for s in data["segments"]]
            data = {**data, "minutes": round(sum(s.minutes for s in segments), 2)}
            if all(s.speed_kmh for s in segments):
                data["distance_km"] = round(sum(s.minutes / 60 * s.speed_kmh for s in segments), 2) or None
        return data

    @model_validator(mode="after")
    def sets_or_minutes(self) -> Self:
        if self.minutes is None and (not self.sets or self.distance_km is not None):
            raise ValueError(f"{self.name}: add at least one set (kg and reps), or minutes for cardio.")
        if self.minutes is not None and self.sets:
            raise ValueError(f"{self.name}: log sets or minutes, not both.")
        return self


def canonical_parts(parts: list[BodyPart]) -> list[BodyPart]:
    """Deduplicated, in BodyPart order, so a split has one spelling. Cardio is a split
    only on its own: cardio added to a Chest + Triceps day is still that split."""
    unique = set(parts)
    if len(unique) > 1:
        unique.discard(BodyPart.CARDIO)
    return sorted(unique, key=_PART_ORDER.index)


def split_label(parts: list[BodyPart]) -> str:
    return " + ".join(part.value.capitalize() for part in canonical_parts(parts))


BodyParts = Annotated[list[BodyPart], Field(min_length=1, max_length=len(BodyPart)), AfterValidator(canonical_parts)]


class WorkoutLog(StrictModel):
    """What the dashboard (exercises) and the Shortcut (log text) send: one or the other."""

    status: Literal["draft", "finished"] = "finished"
    session: Session = Field(default_factory=Session)
    revision: int = Field(default=0, ge=0)
    performed_on: date
    body_parts: BodyParts
    log: str | None = Field(default=None, min_length=1, max_length=4000)
    exercises: list[Exercise] | None = Field(default=None, max_length=MAX_EXERCISES)
    notes: str | None = Field(default=None, max_length=500)

    @model_validator(mode="after")
    def log_or_exercises(self) -> Self:
        if self.status == "finished" and self.exercises == []:
            raise ValueError("Add an exercise to finish the session.")
        if (self.log is None) == (self.exercises is None):
            raise ValueError("Send the workout as either a log or a list of exercises.")
        return self


class Workout(Record):
    status: Literal["draft", "finished"] = "finished"
    session: Session = Field(default_factory=Session)
    revision: int = Field(default=0, ge=0)
    performed_on: date
    body_parts: BodyParts
    exercises: list[Exercise] = Field(max_length=MAX_EXERCISES)
    notes: str | None = Field(default=None, max_length=500)

    @property
    def partial(self) -> bool:
        return self.session.planned_sets > sum(len(e.sets) for e in self.exercises)


class Split(StrictModel):
    body_parts: list[BodyPart]
    last_performed_on: date | None
    log: str  # the last workout of this split in log format, to start from; empty if never logged
    exercises: list[Exercise]  # the same workout's exercises; empty if never logged


ASSIST_STEP_KG = 5.0  # assistance stacks move in plates of about 5 kg


def is_assisted(name: str) -> bool:
    """An assisted machine (pull-up, dip): the weight helps you, so less weight is harder."""
    return "assisted" in exercise_key(name)


def top_weight(name: str, weights: list[float]) -> float:
    """The hardest weight: the heaviest, or on an assisted machine the least assistance."""
    return min(weights) if is_assisted(name) else max(weights)


# Double progression: stay at a weight until every set at it reaches TARGET_REPS, then add
# STEP_KG; if the reps fell away under LOW_REPS within the session, drop about 10% and build
# back up. Steady low reps (such as 5x5) are a deliberate heavy plan and keep their weight.
TARGET_REPS = 12
LOW_REPS = 6
STEP_KG = 2.5


class Suggestion(StrEnum):
    INCREASE = "increase"
    KEEP = "keep"
    DECREASE = "decrease"


HISTORY_SESSIONS = 84  # top sets kept per exercise for its progress chart


class TopSet(StrictModel):
    performed_on: date
    weight_kg: float
    reps: int  # most reps at that weight in the session


class ExerciseProgress(StrictModel):
    name: str
    sessions: int
    last_performed_on: date
    last_top_weight_kg: float
    last_volume_kg: float  # sum of weight x reps in the last session
    previous_top_weight_kg: float | None  # top weight in the session before the last
    best_top_weight_kg: float
    last_top_reps: list[int]  # reps of each set at the top weight in the last session
    assisted: bool  # an assisted machine: the "top" weight is the least assistance, and progress lowers it
    suggestion: Suggestion | None  # None for bodyweight-only exercises
    suggested_weight_kg: float | None
    target_reps: str = "8–12"
    last_effort: str | None = None
    history: list[TopSet]  # the top set of each of the last HISTORY_SESSIONS sessions, oldest first


def suggest_load(
    top_kg: float, reps: list[int], assisted: bool = False, step: float | None = None,
    high: int = TARGET_REPS, effort: str | None = None, low: int = 8,
) -> tuple[Suggestion, float] | None:
    """Next session's weight from the last session's sets at the top weight. INCREASE means
    harder: more weight, or on an assisted machine less assistance; DECREASE means easier."""
    if top_kg <= 0:
        return None  # bodyweight, or no assistance left: progress by adding reps
    step = step or (ASSIST_STEP_KG if assisted else STEP_KG)
    if min(reps) >= high and effort != "Max":
        return Suggestion.INCREASE, round(max(top_kg - step, 0) if assisted else top_kg + step, 4)
    if min(reps) < min(LOW_REPS, low) and min(reps) < reps[0]:
        lighter = (math.ceil(top_kg * 1.1 / step) if assisted else math.floor(top_kg * 0.9 / step)) * step
        if lighter > 0:
            return Suggestion.DECREASE, round(lighter, 4)
    return Suggestion.KEEP, top_kg


def exercise_key(name: str) -> str:
    """Names match case-insensitively, ignoring extra spaces."""
    key = " ".join(name.lower().split())
    return {"bench press": "barbell bench press", "lat pull down": "lat pulldown"}.get(key, key)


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
        sets, cardio, segments = [], {}, []
        for token in sets_text.split(","):
            if (segment := _SEGMENT.match(token.strip())) and (segment[2] or segment[3]):
                speed, incline = (float(v) if v else None for v in (segment[2], segment[3]))
                try:
                    segments.append(CardioSegment(minutes=float(segment[1]), speed_kmh=speed, incline_pct=incline))
                except ValueError:
                    raise ValueError(f"Line {number}: a segment is 1-600 min, up to 30 km/h and 0-40% incline.") from None
                continue
            if cardio_match := _CARDIO.match(token.strip()):
                cardio["minutes" if cardio_match[2].lower() == "min" else "distance_km"] = float(cardio_match[1])
                continue
            match = _SET.match(token.strip())
            if not match:
                raise ValueError(f"Line {number}: {_FORMAT_HINT}.")
            weight, reps, repeat = float(match[1]), int(match[2]), int(match[3] or 1)
            if not (0 <= weight <= 1000 and 1 <= reps <= 1000 and 1 <= repeat <= MAX_SETS):
                raise ValueError(f"Line {number}: weight must be 0-1000 kg, reps 1-1000, and sets 1-{MAX_SETS}.")
            sets.extend(WorkoutSet(weight_kg=weight, reps=reps) for _ in range(repeat))
        if len(sets) > MAX_SETS:
            raise ValueError(f"Line {number}: at most {MAX_SETS} sets per exercise.")
        if segments:
            if sets or cardio or len(segments) > MAX_SEGMENTS:
                raise ValueError(f"Line {number}: write cardio as segments only, up to {MAX_SEGMENTS}, e.g. '20 min @ 5 km/h 12%'.")
            exercises.append(Exercise(name=name, segments=segments))
            continue
        if cardio and (sets or "minutes" not in cardio or not 0 < cardio["minutes"] <= 600 or not 0 < cardio.get("distance_km", 1) <= 300):
            raise ValueError(f"Line {number}: cardio is minutes (1-600) and, optionally, km (up to 300), with no sets.")
        exercises.append(Exercise(name=name, sets=sets, **cardio))
    if not exercises:
        raise ValueError(f"The log is empty: {_FORMAT_HINT}.")
    if len(exercises) > MAX_EXERCISES:
        raise ValueError(f"At most {MAX_EXERCISES} exercises per workout.")
    return exercises


def format_segment(segment: CardioSegment) -> str:
    speed = f" {segment.speed_kmh:g} km/h" if segment.speed_kmh is not None else ""
    incline = f" {segment.incline_pct:g}%" if segment.incline_pct is not None else ""
    return f"{segment.minutes:g} min @{speed}{incline}"


def format_log(exercises: list[Exercise]) -> str:
    """The inverse of parse_log: consecutive identical sets are written once with xSETS."""
    lines = []
    for exercise in exercises:
        if exercise.segments:
            lines.append(f"{exercise.name}: " + ", ".join(map(format_segment, exercise.segments)))
            continue
        if exercise.minutes is not None:
            distance = f", {exercise.distance_km:g} km" if exercise.distance_km is not None else ""
            lines.append(f"{exercise.name}: {exercise.minutes:g} min{distance}")
            continue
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
            splits[label] = Split(
                body_parts=workout.body_parts,
                last_performed_on=workout.performed_on,
                log=format_log(workout.exercises),
                exercises=workout.exercises,
            )
    for parts in DEFAULT_SPLITS:
        splits.setdefault(split_label(list(parts)), Split(body_parts=list(parts), last_performed_on=None, log="", exercises=[]))
    return splits


def summarize_progress(workouts: list[Workout], profile: TrainingProfile | None = None) -> list[ExerciseProgress]:
    """Per exercise: sessions, last session's top weight and volume, the previous
    session's top weight, and the best top weight, over the workouts given."""
    newest_first = _newest_first(workouts)
    sessions: dict[str, list[tuple[Workout, list[WorkoutSet]]]] = {}
    for workout in newest_first:
        sets_by_key: dict[str, list[WorkoutSet]] = {}
        for exercise in workout.exercises:
            working = [s for s in exercise.sets if s.kind != "warm-up"]
            if working:
                sets_by_key.setdefault(exercise_key(exercise.name), []).extend(working)
        for key, sets in sets_by_key.items():
            sessions.setdefault(key, []).append((workout, sets))

    summaries = []
    for key, history in sessions.items():
        last_workout, last_sets = history[0]
        name = next(e.name for e in last_workout.exercises if exercise_key(e.name) == key)
        assisted = is_assisted(name)
        tops = [top_weight(name, [s.weight_kg for s in sets]) for _, sets in history]
        top_reps = [s.reps for s in last_sets if s.weight_kg == tops[0]]
        pref = profile.lifts.get(key) if profile else None
        effort = next((e.effort for e in last_workout.exercises if exercise_key(e.name) == key and e.effort), None)
        low, high = profile.rep_range(key) if profile else (8, TARGET_REPS)
        step = pref.step if pref else (ASSIST_STEP_KG if assisted else STEP_KG)
        suggestion, suggested = suggest_load(tops[0], top_reps, assisted, step, high, effort, low) or (None, None)
        target = f"{low}–{high}"
        if not tops[0]:
            target = f"{max(top_reps) + 1}+"
        elif suggestion == Suggestion.KEEP and max(top_reps) < high and min(top_reps) >= low:
            target = f"{max(top_reps) + 1}+"
        summaries.append(
            ExerciseProgress(
                name=name,
                sessions=len(history),
                last_performed_on=last_workout.performed_on,
                last_top_weight_kg=tops[0],
                last_volume_kg=sum(s.weight_kg * s.reps for s in last_sets),
                previous_top_weight_kg=tops[1] if len(tops) > 1 else None,
                best_top_weight_kg=top_weight(name, tops),
                last_top_reps=top_reps,
                assisted=assisted,
                suggestion=suggestion,
                suggested_weight_kg=suggested,
                target_reps=target,
                last_effort=effort,
                history=[
                    TopSet(performed_on=w.performed_on, weight_kg=top, reps=max(s.reps for s in sets if s.weight_kg == top))
                    for (w, sets), top in reversed(list(zip(history, tops, strict=True))[:HISTORY_SESSIONS])
                ],
            )
        )
    return sorted(summaries, key=lambda p: (-p.last_performed_on.toordinal(), exercise_key(p.name)))
