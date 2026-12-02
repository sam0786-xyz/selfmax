"""Body API: log workouts, list history, splits to start from, progression summaries."""

import uuid
from datetime import UTC, datetime

from fastapi import APIRouter, Depends, HTTPException, Path, Query

from app.body.store import WorkoutStore, get_store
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
from app.platform import config
from app.platform.auth import require_access
from app.platform.schemas import Domain, Provenance

PROGRESS_WINDOW = 200  # most recent workouts considered for progression and splits

router = APIRouter(prefix="/v1/body", dependencies=[Depends(require_access)])


@router.post("/workouts", status_code=201)
def create_workout(body: WorkoutLog, store: WorkoutStore = Depends(get_store)) -> Workout:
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
def list_workouts(limit: int = Query(default=50, ge=1, le=200), store: WorkoutStore = Depends(get_store)) -> list[Workout]:
    return store.recent(limit)


@router.get("/workouts/progress")
def workout_progress(store: WorkoutStore = Depends(get_store)) -> list[ExerciseProgress]:
    return summarize_progress(store.recent(PROGRESS_WINDOW))


@router.get("/splits")
def list_splits(store: WorkoutStore = Depends(get_store)) -> dict[str, Split]:
    return summarize_splits(store.recent(PROGRESS_WINDOW))


@router.delete("/workouts/{workout_id}", status_code=204)
def delete_workout(workout_id: str = Path(pattern=r"^[0-9a-f]{32}$"), store: WorkoutStore = Depends(get_store)) -> None:
    if not store.delete(workout_id):
        raise HTTPException(status_code=404, detail="Workout not found.")
