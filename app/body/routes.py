"""Body API: workouts (history, splits, progression) and meals (estimate, confirm, daily totals)."""

import uuid
from datetime import UTC, datetime

from fastapi import APIRouter, Depends, HTTPException, Path, Query

from app.body import meals
from app.body.meals import DayTotals, Meal, MealDescription, MealDraft, MealIn
from app.body.store import DatedStore, get_meal_store, get_store
from app.body.workouts import (
    SCHEMA_VERSION,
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
from app.platform.schemas import Domain, Provenance

PROGRESS_WINDOW = 200  # most recent workouts considered for progression and splits
MEALS_WINDOW = 200  # most recent meals considered for daily totals
RECORD_ID = r"^[0-9a-f]{32}$"

router = APIRouter(prefix="/v1/body", dependencies=[Depends(require_access)])


@router.post("/workouts", status_code=201)
def create_workout(body: WorkoutLog, store: DatedStore[Workout] = Depends(get_store)) -> Workout:
    try:
        exercises = parse_log(body.log)
    except ValueError as error:
        raise HTTPException(status_code=422, detail=str(error))
    workout = Workout(
        id=uuid.uuid4().hex,
        domain=Domain.BODY,
        owner=config.OWNER,
        schema_version=SCHEMA_VERSION,
        provenance=Provenance.USER_ENTERED,
        created_at=datetime.now(UTC),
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


@router.get("/workouts/progress")
def workout_progress(store: DatedStore[Workout] = Depends(get_store)) -> list[ExerciseProgress]:
    return summarize_progress(store.recent(PROGRESS_WINDOW))


@router.get("/splits")
def list_splits(store: DatedStore[Workout] = Depends(get_store)) -> dict[str, Split]:
    return summarize_splits(store.recent(PROGRESS_WINDOW))


@router.delete("/workouts/{workout_id}", status_code=204)
def delete_workout(workout_id: str = Path(pattern=RECORD_ID), store: DatedStore[Workout] = Depends(get_store)) -> None:
    if not store.delete(workout_id):
        raise HTTPException(status_code=404, detail="Workout not found.")


# --- Meals ---


@router.post("/meals/estimate")
def estimate_meal(body: MealDescription) -> MealDraft:
    """Estimate items and macros for a description. Nothing is stored until the user saves."""
    try:
        draft = meals.estimate_meal(body.description.strip())
    except model.ModelUnavailable as error:
        if error.reason == "limit_reached":
            raise HTTPException(status_code=429, detail="Today's estimate limit is reached. Enter the meal by hand.")
        raise HTTPException(status_code=503, detail="Meal estimates are unavailable. Enter the meal by hand.")
    if not draft.items:
        raise HTTPException(status_code=422, detail="No food found in that description.")
    return draft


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
