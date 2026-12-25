"""Skincare products, morning and evening routines, and routine logs.

A routine is an ordered list of products; a step can be limited to certain
weekdays (for example retinol on Monday, Wednesday and Friday). Each day the
user logs a routine once, unticking any step they skipped; logging again
replaces that day's log. Streaks and product usage are computed from the logs.
"""

from datetime import date, timedelta
from enum import StrEnum
from typing import Annotated

from pydantic import Field, field_validator, model_validator

from app.platform.schemas import Record, StrictModel

SCHEMA_VERSION = 1
MAX_STEPS = 15
BACKFILL_DAYS = 7  # how far back a routine can be logged
USAGE_DAYS = 30

Name = Annotated[str, Field(min_length=1, max_length=80)]


class ProductStatus(StrEnum):
    ACTIVE = "active"
    RETIRED = "retired"


def _clean_ingredients(ingredients: list[str]) -> list[str]:
    cleaned = [i.strip() for i in ingredients if i.strip()]
    if any(len(i) > 60 for i in cleaned):
        raise ValueError("each ingredient is at most 60 characters")
    return cleaned


class Product(Record):
    name: Name
    brand: str | None = Field(default=None, max_length=60)
    ingredients: list[str] = Field(default_factory=list, max_length=20)  # key actives, e.g. "Retinol 0.3%"
    status: ProductStatus = ProductStatus.ACTIVE


class ProductIn(StrictModel):
    name: Name
    brand: str | None = Field(default=None, max_length=60)
    ingredients: list[str] = Field(default_factory=list, max_length=20)

    @field_validator("ingredients")
    @classmethod
    def clean(cls, ingredients: list[str]) -> list[str]:
        return _clean_ingredients(ingredients)


class ProductPatch(StrictModel):
    """Only the fields sent are changed; send brand as null to clear it."""

    name: str | None = Field(default=None, min_length=1, max_length=80)
    brand: str | None = Field(default=None, max_length=60)
    ingredients: list[str] | None = Field(default=None, max_length=20)
    status: ProductStatus | None = None

    @field_validator("ingredients")
    @classmethod
    def clean(cls, ingredients: list[str] | None) -> list[str] | None:
        return None if ingredients is None else _clean_ingredients(ingredients)


class ProductView(Product):
    last_used_on: date | None
    uses_30d: int


class RoutineName(StrEnum):
    MORNING = "morning"
    EVENING = "evening"


class Step(StrictModel):
    product_id: str = Field(min_length=1)
    days: list[int] = Field(default_factory=list, max_length=7)  # 0 = Monday ... 6 = Sunday; empty means every day

    @field_validator("days")
    @classmethod
    def weekdays(cls, days: list[int]) -> list[int]:
        if any(d < 0 or d > 6 for d in days):
            raise ValueError("days are 0 (Monday) to 6 (Sunday)")
        unique = sorted(set(days))
        return [] if len(unique) == 7 else unique


class Routines(StrictModel):
    morning: list[Step] = Field(default_factory=list, max_length=MAX_STEPS)
    evening: list[Step] = Field(default_factory=list, max_length=MAX_STEPS)

    @model_validator(mode="after")
    def one_step_per_product(self):
        for steps in (self.morning, self.evening):
            ids = [s.product_id for s in steps]
            if len(ids) != len(set(ids)):
                raise ValueError("a product appears once per routine")
        return self

    def steps(self, routine: RoutineName) -> list[Step]:
        return self.morning if routine == RoutineName.MORNING else self.evening


class LoggedProduct(StrictModel):
    product_id: str
    name: str  # a copy, so history still reads well if a product is renamed or deleted


class RoutineLogIn(StrictModel):
    used: list[str] = Field(min_length=1, max_length=MAX_STEPS)
    skipped: list[str] = Field(default_factory=list, max_length=MAX_STEPS)


class RoutineLog(Record):
    logged_on: date
    routine: RoutineName
    used: list[LoggedProduct]
    skipped: list[LoggedProduct]


class DueStep(StrictModel):
    product_id: str
    name: str
    brand: str | None


class RoutineToday(StrictModel):
    routine: RoutineName
    due: list[DueStep]  # today's steps, in order
    log: RoutineLog | None
    streak: int  # days in a row logged, counting today once it is logged
    scheduled: list[bool]
    last_7: list[bool]  # whether it was logged on each of the last 7 days, oldest first, today last


class SkinToday(StrictModel):
    date: date
    morning: RoutineToday
    evening: RoutineToday


def log_id(logged_on: date, routine: RoutineName) -> str:
    return f"{logged_on.isoformat()}-{routine.value}"


def due_steps(steps: list[Step], products: dict[str, Product], day: date) -> list[DueStep]:
    due = []
    for step in steps:
        product = products.get(step.product_id)
        if product is None or product.status != ProductStatus.ACTIVE:
            continue
        if step.days and day.weekday() not in step.days:
            continue
        due.append(DueStep(product_id=product.id, name=product.name, brand=product.brand))
    return due


def streak(logged: set[date], today: date) -> int:
    """Consecutive logged days ending today, or yesterday while today is not logged yet."""
    day = today if today in logged else today - timedelta(days=1)
    count = 0
    while day in logged:
        count += 1
        day -= timedelta(days=1)
    return count


def routine_today(
    routine: RoutineName, routines: Routines, products: dict[str, Product], logs: list[RoutineLog], today: date
) -> RoutineToday:
    mine = [log for log in logs if log.routine == routine]
    logged = {log.logged_on for log in mine}
    return RoutineToday(
        routine=routine,
        due=due_steps(routines.steps(routine), products, today),
        log=next((log for log in mine if log.logged_on == today), None),
        streak=streak(logged, today),
        scheduled=[bool(due_steps(routines.steps(routine), products, today - timedelta(days=i))) for i in range(6, -1, -1)],
        last_7=[today - timedelta(days=back) in logged for back in range(6, -1, -1)],
    )


def usage(logs: list[RoutineLog], today: date) -> dict[str, tuple[date, int]]:
    """Per product: the last day it was used, and on how many routine logs in the last 30 days."""
    since = today - timedelta(days=USAGE_DAYS - 1)
    result: dict[str, tuple[date, int]] = {}
    for log in logs:
        for used in log.used:
            last, count = result.get(used.product_id, (log.logged_on, 0))
            result[used.product_id] = (max(last, log.logged_on), count + (1 if log.logged_on >= since else 0))
    return result


DAY_NAMES = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"]


def describe_routines(routines: Routines, products: list[Product]) -> dict:
    """Active products' names, key ingredients and weekdays per routine, for a model prompt. No IDs or brands."""
    active = {p.id: p for p in products if p.status == ProductStatus.ACTIVE}

    def steps(routine: list[Step]) -> list[dict]:
        return [
            {
                "product": active[s.product_id].name,
                "ingredients": active[s.product_id].ingredients,
                "days": [DAY_NAMES[d] for d in s.days] or "every day",
            }
            for s in routine
            if s.product_id in active
        ]

    return {"morning": steps(routines.morning), "evening": steps(routines.evening)}
