"""One reviewed wearable reading per local date. Cumulative counters replace earlier readings."""

import re
from datetime import date, datetime, timedelta
from statistics import mean
from typing import Annotated

from pydantic import Field, ValidationError

from app.body.meals import DayTotals, Targets
from app.platform.schemas import Record, StrictModel

Score = Annotated[int, Field(ge=0, le=100)]
Minutes = Annotated[int, Field(ge=0, le=1440)]
Calories = Annotated[float, Field(ge=0, le=30000)]


class Metrics(StrictModel):
    sleep_score: Score | None = None
    recovery: Score | None = None
    effort: Score | None = None
    sleep_minutes: Minutes | None = None
    deep_minutes: Minutes | None = None
    rem_minutes: Minutes | None = None
    steps: int | None = Field(default=None, ge=0, le=300000)
    distance_km: float | None = Field(default=None, ge=0, le=500)
    active_kcal: Calories | None = None
    resting_kcal: Calories | None = None
    total_kcal: Calories | None = None
    hrv: float | None = Field(default=None, gt=0, le=1000)
    resting_hr: int | None = Field(default=None, gt=0, le=300)
    stress: Score | None = None
    spo2: float | None = Field(default=None, gt=0, le=100)
    respiration: float | None = Field(default=None, gt=0, le=100)
    training_load: float | None = Field(default=None, ge=0, le=100000)
    vo2_max: float | None = Field(default=None, gt=0, le=200)

    def burned(self) -> float | None:
        if self.total_kcal is not None:
            return self.total_kcal
        if self.resting_kcal is not None and self.active_kcal is not None:
            return self.resting_kcal + self.active_kcal
        return None


class ReadingIn(StrictModel):
    day: date
    metrics: Metrics
    revision: int = Field(ge=0)
    complete: bool = False
    food_kcal: float | None = None


class Reading(Record, ReadingIn):
    pass


class Screenshot(StrictModel):
    data: str = Field(min_length=1, max_length=12_000_000)


LABELS = {
    "sleep_score": r"sleep score|sleep quality",
    "recovery": r"recovery(?: score)?",
    "effort": r"(?:daily )?effort(?: score)?",
    "sleep_minutes": r"(?<!deep )(?<!rem )(?<!light )(?<!core )(?:total )?sleep(?: time| duration)?|time asleep",
    "deep_minutes": r"deep(?: sleep)?",
    "rem_minutes": r"rem(?: sleep)?",
    "steps": r"(?:total )?steps",
    "distance_km": r"distance",
    "active_kcal": r"active (?:calories|energy|kcal)",
    "resting_kcal": r"(?:resting|basal) (?:calories|energy|kcal)|bmr(?: calories)?",
    "total_kcal": r"total (?:calories|energy|kcal)(?: burned)?|tdee",
    "hrv": r"hrv|heart rate variability",
    "resting_hr": r"resting (?:heart rate|hr)|rhr",
    "stress": r"stress(?: score)?",
    "spo2": r"spo2|blood oxygen",
    "respiration": r"respiratory rate|respiration",
    "training_load": r"training load",
    "vo2_max": r"vo2 max",
}


def preview(text: str, today: date) -> dict:
    text = text.lower().replace("₂", "2")
    found = set()
    for raw in re.findall(r"\b(?:\d{4}-\d{2}-\d{2}|\d{1,2}/\d{1,2}/\d{4}|\d{1,2} [a-z]{3,9},? \d{4}|yesterday|today)\b", text):
        if raw in {"today", "yesterday"}:
            found.add(today - timedelta(days=int(raw == "yesterday")))
        for fmt in ("%Y-%m-%d", "%d/%m/%Y", "%d %b %Y", "%d %B %Y"):
            try:
                found.add(datetime.strptime(raw.replace(",", ""), fmt).date())
                break
            except ValueError:
                continue
    values, unclear = {}, []
    for key, label in LABELS.items():
        duration = key.endswith("_minutes")
        pattern = r"(\d{1,2})\s*(?:h(?:rs?)?|:)\s*(\d{1,2})\s*m?(?:in)?" if duration else r"(\d[\d,]*(?:\.\d+)?)"
        candidates = set()
        for match in re.finditer(rf"\b(?:{label})\b[\s:·-]*{pattern}", text):
            if duration and int(match[2]) >= 60:
                continue
            if key == "distance_km" and not re.match(r"\s*km\b", text[match.end() :]):
                continue
            n = int(match[1]) * 60 + int(match[2]) if duration else float(match[1].replace(",", ""))
            candidates.add(n)
        if len(candidates) == 1:
            try:
                values[key] = getattr(Metrics(**{key: candidates.pop()}), key)
            except ValidationError:
                unclear.append(key)
        elif candidates:
            unclear.append(key)
    return {"day": next(iter(found)) if len(found) == 1 else None, "metrics": values, "unclear": unclear}


def daily(day: date, reading: Reading | None, meals: DayTotals | None) -> dict:
    m = reading.metrics if reading else Metrics()
    food = meals.calories_kcal if meals else None
    burned = m.burned()
    delta = round(food - burned, 1) if food is not None and burned else None
    complete = bool(reading and reading.complete and delta is not None and food == reading.food_kcal)
    return {
        "day": day,
        "metrics": m.model_dump(exclude_none=True),
        "revision": reading.revision if reading else 0,
        "eaten": food,
        "protein": meals.protein_g if meals else None,
        "burned": burned,
        "balance": delta,
        "complete": complete,
    }


def report(today: date, readings: list[Reading], totals: list[DayTotals], targets: Targets) -> dict:
    by_day = {r.day: r for r in readings}
    meals = {m.eaten_on: m for m in totals}
    dates = [today - timedelta(days=i) for i in range(28)]
    days = [daily(d, by_day.get(d), meals.get(d)) for d in dates]
    week = [d for d in days[:7] if d["complete"]]
    balance = round(sum(d["balance"] for d in week)) if week else None
    now = days[0]["metrics"]
    # Display cues only. Never change the training schedule or exercises from scores.
    reasons = []
    if now.get("recovery", 100) <= 33:
        reasons.append("Low recovery")
    if now.get("sleep_score", 100) <= 40:
        reasons.append("Low sleep score")
    if now.get("effort", 0) >= 81:
        reasons.append("High effort already today")
    insights = []
    for key, label in [("sleep_score", "Sleep"), ("recovery", "Recovery"), ("effort", "Effort")]:
        recent, prior = ([d["metrics"][key] for d in group if key in d["metrics"]] for group in (days[:7], days[7:14]))
        if len(recent) >= 3 and len(prior) >= 3:
            insights.append(f"{label} averaged {mean(recent):.0f} over {len(recent)} days, versus {mean(prior):.0f} last week.")
    if targets.protein_g and week:
        hit = sum(d["protein"] >= targets.protein_g for d in week)
        insights.append(f"Protein target reached on {hit} of {len(week)} complete days.")
    if len(week) == 7 and targets.goal in ("Muscle gain", "Fat loss"):
        if (balance < 0 and targets.goal == "Muscle gain") or (balance > 0 and targets.goal == "Fat loss"):
            insights.append(f"Review your {targets.goal.lower()} goal alongside your weight trend. Band calories are estimates.")
    return {
        "days": days,
        "food_target": targets.calories_kcal,
        "week_balance": balance,
        "count": len(week),
        "reasons": reasons,
        "insights": insights,
        "goal": targets.goal,
    }
