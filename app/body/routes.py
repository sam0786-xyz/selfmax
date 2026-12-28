"""Body API: workouts (history, splits, progression), weekly progress check-ins, and meals (estimate, confirm, daily totals)."""

import base64
import binascii
import uuid
from collections.abc import Callable
from datetime import UTC, datetime, timedelta

from fastapi import APIRouter, Depends, HTTPException, Path, Query

from app.body import checkins, insights, meals, plan, recovery, screenshot
from app.body.checkins import CheckIn, CheckInIn
from app.body.exercises import CATALOGUE, CatalogueEntry
from app.body.meals import DayTotals, Meal, MealDescription, MealDraft, MealIn, MealPhoto, MealRecheck, Targets
from app.body.store import (
    DatedStore,
    TargetsStore,
    TrainingStore,
    get_checkin_store,
    get_meal_store,
    get_recovery_store,
    get_store,
    get_targets_store,
    get_training_store,
)
from app.body.workouts import (
    SCHEMA_VERSION,
    BodyPart,
    ExerciseProgress,
    Split,
    TrainingProfile,
    Workout,
    WorkoutLog,
    parse_log,
    summarize_progress,
    summarize_splits,
)
from app.platform import config, model, ocr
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
    return _save_workout(workout_id, existing.created_at if existing else datetime.now(UTC), body, store, existing)


def _save_workout(
    workout_id: str, created_at: datetime, body: WorkoutLog, store: DatedStore[Workout], previous: Workout | None = None
) -> Workout:
    if body.performed_on > _today():
        raise HTTPException(status_code=422, detail="Choose today or an earlier workout date.")
    if body.exercises is not None:
        exercises = [e.model_copy(update={"name": " ".join(e.name.split())}) for e in body.exercises]
    else:
        try:
            exercises = parse_log(body.log or "")
        except ValueError as error:
            raise HTTPException(status_code=422, detail=str(error))
    workout = Workout(
        id=workout_id,
        status=body.status,
        session=body.session,
        revision=body.revision,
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
    if previous and workout == previous:
        return previous
    # Revision 0: saved before drafts existed, and possibly still open on the phone.
    if previous and previous.revision and (
        body.revision <= previous.revision or (previous.status == "finished" and body.status == "draft")
    ):
        raise HTTPException(status_code=409, detail="A newer session exists. Check History before replacing it.")
    if not store.replace(workout, previous):
        raise HTTPException(status_code=409, detail="The workout changed while saving. Review your changes.")
    return workout


def _finished(store, limit=PROGRESS_WINDOW):
    return [w for w in store.recent(limit) if w.status == "finished"]


@router.get("/workouts")
def list_workouts(limit: int = Query(default=50, ge=1, le=200), store: DatedStore[Workout] = Depends(get_store)) -> list[Workout]:
    return _finished(store, limit)


@router.get("/exercises")
def list_exercises() -> list[CatalogueEntry]:
    """Exercises found in a typical gym, to pick from."""
    return CATALOGUE


@router.get("/workouts/progress")
def workout_progress(
    store: DatedStore[Workout] = Depends(get_store), settings: TrainingStore = Depends(get_training_store),
) -> list[ExerciseProgress]:
    return summarize_progress(_finished(store), settings.get())


@router.get("/workouts/weekly-sets")
def weekly_sets(store: DatedStore[Workout] = Depends(get_store)) -> insights.WeeklySets:
    """Sets per muscle over the last 7 days, against the usual weekly range."""
    return insights.weekly_sets(_today(), _finished(store))


@router.get("/training")
def training(
    store: DatedStore[Workout] = Depends(get_store), settings: TrainingStore = Depends(get_training_store),
    parts: list[BodyPart] | None = Query(default=None, max_length=len(BodyPart)),
):
    """A single snapshot keeps the plan, splits, history and charts consistent."""
    profile = settings.get()
    records = store.recent(PROGRESS_WINDOW)
    workouts = [w for w in records if w.status == "finished"]
    day = _today()
    today = plan.plan_for(day, workouts, parts, profile)
    if parts:
        return today
    return {
        "plan": today, "profile": profile, "workouts": workouts, "catalogue": CATALOGUE,
        "drafts": [w for w in records if w.status == "draft"],
        "progress": summarize_progress(workouts, profile), "splits": summarize_splits(workouts),
        "weekly": insights.training_week(day, workouts, profile),
    }


@router.put("/training/profile")
def save_profile(profile: TrainingProfile, settings: TrainingStore = Depends(get_training_store)) -> TrainingProfile:
    settings.set(profile)
    return profile


@router.get("/training/{workout_id}/summary")
@router.get("/workouts/{workout_id}/summary")
def workout_summary(
    workout_id: str = Path(pattern=RECORD_ID), store: DatedStore[Workout] = Depends(get_store),
    settings: TrainingStore = Depends(get_training_store),
) -> insights.WorkoutSummary:
    workout = store.get(workout_id)
    if workout is None or workout.status != "finished":
        raise HTTPException(status_code=404, detail="Workout not found.")
    return insights.summarize_workout(workout, _finished(store), settings.get())


@router.get("/splits")
def list_splits(store: DatedStore[Workout] = Depends(get_store)) -> dict[str, Split]:
    return summarize_splits(_finished(store))


@router.get("/plan")
def todays_plan(
    parts: list[BodyPart] | None = Query(default=None, max_length=len(BodyPart)),
    store: DatedStore[Workout] = Depends(get_store),
    settings: TrainingStore = Depends(get_training_store),
) -> plan.DayPlan:
    """Today's plan, with exercises and weights from your own workouts: for the parts given, or for
    the suggested split (the weekly routine, shifted after a missed day)."""
    return plan.plan_for(_today(), _finished(store), parts, settings.get())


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
    return _save_meal(uuid.uuid4().hex, body, store)


@router.put("/meals/{meal_id}")
def update_meal(body: MealIn, meal_id: str = Path(pattern=RECORD_ID), store: DatedStore[Meal] = Depends(get_meal_store)) -> Meal:
    previous = store.get(meal_id)
    if not previous:
        raise HTTPException(status_code=404, detail="Meal not found.")
    return _save_meal(meal_id, body, store, previous)


def _save_meal(meal_id: str, body: MealIn, store: DatedStore[Meal], previous: Meal | None = None):
    source = body.model or (previous.model if previous else None)
    meal = Meal(
        id=meal_id,
        domain=Domain.BODY,
        owner=config.OWNER,
        schema_version=meals.SCHEMA_VERSION,
        # Estimated meals stay model_estimated with the model name, even after the user corrects them.
        provenance=Provenance.MODEL_ESTIMATED if source else Provenance.USER_ENTERED,
        model=source,
        created_at=previous.created_at if previous else datetime.now(UTC),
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


@router.post("/recovery/preview")
def preview_recovery(body: recovery.Screenshot):
    return screenshot.preview(ocr.read_words(body.data), _today())


@router.get("/recovery")
def get_recovery(
    store: DatedStore[recovery.Reading] = Depends(get_recovery_store),
    food: DatedStore[Meal] = Depends(get_meal_store),
    targets: TargetsStore = Depends(get_targets_store),
):
    return recovery.report(_today(), store.recent(28), meals.daily_totals(food.recent(MEALS_WINDOW), 28), targets.get())


@router.put("/recovery")
def save_recovery(
    body: recovery.ReadingIn, store: DatedStore[recovery.Reading] = Depends(get_recovery_store),
    food: DatedStore[Meal] = Depends(get_meal_store),
) -> recovery.Reading:
    today = _today()
    if not today - timedelta(days=27) <= body.day <= today:
        raise HTTPException(422, "Choose a date within the last 28 days.")
    key = body.day.isoformat()
    old = store.get(key)
    if body.revision != (old.revision if old else 0):
        raise HTTPException(409, "The reading changed. Reload before editing.")
    fields = body.metrics.model_dump(exclude_unset=True)
    metrics = old.metrics.model_copy(update=fields) if old else body.metrics
    burned = metrics.burned()
    if burned is not None and burned < max(metrics.active_kcal or 0, metrics.resting_kcal or 0):
        raise HTTPException(422, "Total energy must include resting and active calories.")
    if body.complete:
        logged = next((d for d in meals.daily_totals(food.recent(MEALS_WINDOW), 28) if d.eaten_on == body.day), None)
        if not burned or not logged or logged.calories_kcal != body.food_kcal:
            raise HTTPException(422, "Check the meals and full-day calories burned before confirming this day.")
    if not old and not metrics.model_dump(exclude_none=True):
        raise HTTPException(422, "Enter a reading first.")
    record = recovery.Reading(
        id=key, domain=Domain.BODY, owner=config.OWNER, schema_version=1, created_at=old.created_at if old else datetime.now(UTC),
        provenance=Provenance.USER_ENTERED, day=body.day, metrics=metrics, revision=body.revision + 1,
        complete=body.complete, food_kcal=body.food_kcal if body.complete else None,
    )
    if not store.replace(record, old):
        raise HTTPException(409, "The reading changed. Reload before editing.")
    return record
