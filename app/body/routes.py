"""Body API: workouts (history, splits, progression), weekly progress check-ins, and meals (estimate, confirm, daily totals)."""

import base64
import binascii
import uuid
from collections.abc import Callable
from datetime import UTC, datetime

from fastapi import APIRouter, Depends, HTTPException, Path, Query

from app.body import checkins, insights, meals, plan
from app.body.checkins import CheckIn, CheckInIn
from app.body.exercises import CATALOGUE, CatalogueEntry
from app.body.meals import DayTotals, Meal, MealDescription, MealDraft, MealIn, MealPhoto, MealRecheck, Targets
from app.body.store import DatedStore, TargetsStore, get_checkin_store, get_meal_store, get_store, get_targets_store
from app.body.workouts import (
    SCHEMA_VERSION,
    BodyPart,
    ExerciseProgress,
    Split,
    Workout,
    WorkoutLog,
    parse_log,
    summarize_progress,
    summarize_splits,
)
from app.platform import config, model
from app.platform.auth import require_access
from app.platform.images import InvalidImage
from app.platform.schemas import Domain, Provenance

PROGRESS_WINDOW = 200  # most recent workouts considered for progression and splits
MEALS_WINDOW = 200  # most recent meals considered for daily totals
RECORD_ID = r"^[0-9a-f]{32}$"

router = APIRouter(prefix="/v1/body", dependencies=[Depends(require_access)])


@router.post("/workouts", status_code=201)
def create_workout(body: WorkoutLog, store: DatedStore[Workout] = Depends(get_store)) -> Workout:
    return _save_workout(uuid.uuid4().hex, datetime.now(UTC), body, store)


@router.put("/workouts/{workout_id}")
def put_workout(
    body: WorkoutLog, workout_id: str = Path(pattern=RECORD_ID), store: DatedStore[Workout] = Depends(get_store)
) -> Workout:
    """Create or replace a workout under an id the dashboard chose, so it can save the same workout
    again and again as sets are entered without making duplicates."""
    existing = store.get(workout_id)
    return _save_workout(workout_id, existing.created_at if existing else datetime.now(UTC), body, store)


def _save_workout(workout_id: str, created_at: datetime, body: WorkoutLog, store: DatedStore[Workout]) -> Workout:
    if body.exercises is not None:
        exercises = [e.model_copy(update={"name": " ".join(e.name.split())}) for e in body.exercises]
    else:
        try:
            exercises = parse_log(body.log or "")
        except ValueError as error:
            raise HTTPException(status_code=422, detail=str(error))
    workout = Workout(
        id=workout_id,
        domain=Domain.BODY,
        owner=config.OWNER,
        schema_version=SCHEMA_VERSION,
        provenance=Provenance.USER_ENTERED,
        created_at=created_at,
        performed_on=body.performed_on,
        body_parts=body.body_parts,
        exercises=exercises,
        notes=(body.notes or "").strip() or None,
    )
    store.add(workout)
    return workout


@router.get("/workouts")
def list_workouts(limit: int = Query(default=50, ge=1, le=200), store: DatedStore[Workout] = Depends(get_store)) -> list[Workout]:
    return store.recent(limit)


@router.get("/exercises")
def list_exercises() -> list[CatalogueEntry]:
    """Exercises found in a typical gym, to pick from."""
    return CATALOGUE


@router.get("/workouts/progress")
def workout_progress(store: DatedStore[Workout] = Depends(get_store)) -> list[ExerciseProgress]:
    return summarize_progress(store.recent(PROGRESS_WINDOW))


@router.get("/workouts/weekly-sets")
def weekly_sets(store: DatedStore[Workout] = Depends(get_store)) -> insights.WeeklySets:
    """Sets per muscle over the last 7 days, against the usual weekly range."""
    return insights.weekly_sets(_today(), store.recent(PROGRESS_WINDOW))


@router.get("/workouts/{workout_id}/summary")
def workout_summary(
    workout_id: str = Path(pattern=RECORD_ID), store: DatedStore[Workout] = Depends(get_store)
) -> insights.WorkoutSummary:
    """A finished workout against the ones before it: volume, new bests, and what to aim for next."""
    workout = store.get(workout_id)
    if workout is None:
        raise HTTPException(status_code=404, detail="Workout not found.")
    return insights.summarize_workout(workout, store.recent(PROGRESS_WINDOW))


@router.get("/splits")
def list_splits(store: DatedStore[Workout] = Depends(get_store)) -> dict[str, Split]:
    return summarize_splits(store.recent(PROGRESS_WINDOW))


@router.get("/plan")
def todays_plan(
    parts: list[BodyPart] | None = Query(default=None, max_length=len(BodyPart)),
    store: DatedStore[Workout] = Depends(get_store),
) -> plan.DayPlan:
    """Today's plan, with exercises and weights from your own workouts: for the parts given, or for
    the suggested split (the weekly routine, shifted after a missed day)."""
    return plan.plan_for(_today(), store.recent(PROGRESS_WINDOW), parts)


def _today():
    return datetime.now(config.LOCAL_TZ).date()


@router.delete("/workouts/{workout_id}", status_code=204)
def delete_workout(workout_id: str = Path(pattern=RECORD_ID), store: DatedStore[Workout] = Depends(get_store)) -> None:
    if not store.delete(workout_id):
        raise HTTPException(status_code=404, detail="Workout not found.")


# --- Weekly progress check-ins ---


@router.post("/checkins", status_code=201)
def create_checkin(body: CheckInIn, store: DatedStore[CheckIn] = Depends(get_checkin_store)) -> CheckIn:
    if body.checked_on > datetime.now(config.LOCAL_TZ).date():
        raise HTTPException(status_code=422, detail="That date is in the future.")
    checkin = CheckIn(
        id=uuid.uuid4().hex,
        domain=Domain.BODY,
        owner=config.OWNER,
        schema_version=checkins.SCHEMA_VERSION,
        provenance=Provenance.USER_ENTERED,
        created_at=datetime.now(UTC),
        **{**body.model_dump(), "notes": (body.notes or "").strip() or None},
    )
    store.add(checkin)
    return checkin


@router.get("/checkins")
def list_checkins(limit: int = Query(default=26, ge=1, le=200), store: DatedStore[CheckIn] = Depends(get_checkin_store)) -> list[CheckIn]:
    return store.recent(limit)


@router.delete("/checkins/{checkin_id}", status_code=204)
def delete_checkin(checkin_id: str = Path(pattern=RECORD_ID), store: DatedStore[CheckIn] = Depends(get_checkin_store)) -> None:
    if not store.delete(checkin_id):
        raise HTTPException(status_code=404, detail="Check-in not found.")


# --- Meals ---


def _draft(estimate: Callable[[], MealDraft], nothing_found: str) -> MealDraft:
    try:
        draft = estimate()
    except InvalidImage as error:
        raise HTTPException(status_code=422, detail=str(error))
    except model.ModelUnavailable as error:
        if error.reason == "limit_reached":
            raise HTTPException(status_code=429, detail="Today's estimate limit is reached. Enter the meal by hand.")
        raise HTTPException(status_code=503, detail="Meal estimates are unavailable. Enter the meal by hand.")
    if not draft.items:
        raise HTTPException(status_code=422, detail=nothing_found)
    return draft


@router.post("/meals/estimate")
def estimate_meal(body: MealDescription) -> MealDraft:
    """Estimate items and macros for a description. Nothing is stored until the user saves."""
    return _draft(lambda: meals.estimate_meal(body.description.strip()), "No food found in that description.")


@router.post("/meals/estimate-photo")
def estimate_meal_photo(body: MealPhoto) -> MealDraft:
    """Estimate from a photo. The photo is re-encoded without metadata, sent once, and not stored."""
    try:
        image = base64.b64decode(body.image_base64, validate=True)
    except binascii.Error:
        raise HTTPException(status_code=422, detail="The photo could not be read.")
    note = (body.note or "").strip() or None
    return _draft(lambda: meals.estimate_meal_photo(image, note), "No food found in that photo.")


@router.post("/meals/recheck")
def recheck_meal(body: MealRecheck) -> MealDraft:
    """Estimate a corrected draft again, with the user's answers to any questions. Nothing is stored."""
    return _draft(lambda: meals.recheck_meal(body), "No food found in that meal.")


@router.post("/meals", status_code=201)
def create_meal(body: MealIn, store: DatedStore[Meal] = Depends(get_meal_store)) -> Meal:
    meal = Meal(
        id=uuid.uuid4().hex,
        domain=Domain.BODY,
        owner=config.OWNER,
        schema_version=meals.SCHEMA_VERSION,
        # Estimated meals stay model_estimated with the model name, even after the user corrects them.
        provenance=Provenance.MODEL_ESTIMATED if body.model else Provenance.USER_ENTERED,
        model=body.model,
        created_at=datetime.now(UTC),
        eaten_on=body.eaten_on,
        description=body.description.strip(),
        items=body.items,
    )
    store.add(meal)
    return meal


@router.get("/meals")
def list_meals(limit: int = Query(default=50, ge=1, le=200), store: DatedStore[Meal] = Depends(get_meal_store)) -> list[Meal]:
    return store.recent(limit)


@router.get("/meals/days")
def meal_days(days: int = Query(default=7, ge=1, le=31), store: DatedStore[Meal] = Depends(get_meal_store)) -> list[DayTotals]:
    return meals.daily_totals(store.recent(MEALS_WINDOW), days)


@router.delete("/meals/{meal_id}", status_code=204)
def delete_meal(meal_id: str = Path(pattern=RECORD_ID), store: DatedStore[Meal] = Depends(get_meal_store)) -> None:
    if not store.delete(meal_id):
        raise HTTPException(status_code=404, detail="Meal not found.")


@router.get("/targets")
def get_targets(store: TargetsStore = Depends(get_targets_store)) -> Targets:
    return store.get()


@router.put("/targets")
def put_targets(body: Targets, store: TargetsStore = Depends(get_targets_store)) -> Targets:
    store.set(body)
    return body
