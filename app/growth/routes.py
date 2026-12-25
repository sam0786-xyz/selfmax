"""Growth API: goals and milestones, weekly priorities, and next-step suggestions."""

import uuid
from datetime import UTC, date, datetime

from fastapi import APIRouter, Depends, HTTPException, Path

from app.growth import goals as growth
from app.growth.goals import (
    FocusSession,
    Goal,
    GoalIn,
    GoalPatch,
    GoalStatus,
    Milestone,
    MilestonePatch,
    MilestonesIn,
    PlannedPriority,
    PrioritiesIn,
    SuggestionDraft,
    WeekPlan,
    WeekView,
    find_milestone,
    week_start_of,
    week_view,
)
from app.growth.store import GoalStore, WeekStore, get_goal_store, get_week_store
from app.platform import config, model
from app.platform.auth import require_access
from app.platform.schemas import Domain, Provenance

RECORD_ID = r"^[0-9a-f]{32}$"
_STATUS_ORDER = {GoalStatus.ACTIVE: 0, GoalStatus.DONE: 1, GoalStatus.ARCHIVED: 2}

router = APIRouter(prefix="/v1/growth", dependencies=[Depends(require_access)])


def _now() -> datetime:
    return datetime.now(UTC)


def _milestone(title: str, due_on: date | None = None, model_name: str | None = None) -> Milestone:
    return Milestone(id=uuid.uuid4().hex, title=title.strip(), due_on=due_on, created_at=_now(), model=model_name)


def _goal_or_404(store: GoalStore, goal_id: str) -> Goal:
    goal = store.get(goal_id)
    if goal is None:
        raise HTTPException(status_code=404, detail="Goal not found.")
    return goal


# --- Goals ---


@router.get("/goals")
def list_goals(store: GoalStore = Depends(get_goal_store)) -> list[Goal]:
    return sorted(store.all(), key=lambda g: (_STATUS_ORDER[g.status], g.created_at))


@router.post("/goals", status_code=201)
def create_goal(body: GoalIn, store: GoalStore = Depends(get_goal_store)) -> Goal:
    goal = Goal(
        id=uuid.uuid4().hex,
        domain=Domain.GROWTH,
        owner=config.OWNER,
        schema_version=growth.SCHEMA_VERSION,
        provenance=Provenance.USER_ENTERED,
        created_at=_now(),
        title=body.title.strip(),
        kind=body.kind,
        milestones=[_milestone(title) for title in body.milestones],
    )
    store.put(goal)
    return goal


@router.patch("/goals/{goal_id}")
def update_goal(body: GoalPatch, goal_id: str = Path(pattern=RECORD_ID), store: GoalStore = Depends(get_goal_store)) -> Goal:
    goal = _goal_or_404(store, goal_id)
    changes = body.model_dump(exclude_none=True)
    if "title" in changes:
        changes["title"] = changes["title"].strip()
    goal = goal.model_copy(update=changes)
    store.put(goal)
    return goal


@router.post("/goals/{goal_id}/sessions")
def add_session(body: FocusSession, goal_id: str = Path(pattern=RECORD_ID), store: GoalStore = Depends(get_goal_store)) -> Goal:
    goal = _goal_or_404(store, goal_id)
    if body.day > _now().astimezone(config.LOCAL_TZ).date() or len(goal.sessions) >= 1000:
        raise HTTPException(status_code=422, detail="Invalid session date or session limit reached.")
    if body.milestone_id and not any(m.id == body.milestone_id for m in goal.milestones):
        raise HTTPException(status_code=422, detail="Choose a milestone from this goal.")
    goal.sessions.append(body)
    store.put(goal)
    return goal


@router.delete("/goals/{goal_id}", status_code=204)
def delete_goal(goal_id: str = Path(pattern=RECORD_ID), store: GoalStore = Depends(get_goal_store)) -> None:
    _goal_or_404(store, goal_id)
    store.delete(goal_id)


# --- Milestones ---


@router.post("/goals/{goal_id}/milestones")
def add_milestones(body: MilestonesIn, goal_id: str = Path(pattern=RECORD_ID), store: GoalStore = Depends(get_goal_store)) -> Goal:
    goal = _goal_or_404(store, goal_id)
    added = [_milestone(m.title, m.due_on, body.model) for m in body.milestones]
    if len(goal.milestones) + len(added) > growth.MAX_MILESTONES:
        raise HTTPException(status_code=422, detail=f"A goal can have at most {growth.MAX_MILESTONES} milestones.")
    goal = goal.model_copy(update={"milestones": goal.milestones + added})
    store.put(goal)
    return goal


@router.patch("/goals/{goal_id}/milestones/{milestone_id}")
def update_milestone(
    body: MilestonePatch,
    goal_id: str = Path(pattern=RECORD_ID),
    milestone_id: str = Path(pattern=RECORD_ID),
    store: GoalStore = Depends(get_goal_store),
) -> Goal:
    goal = _goal_or_404(store, goal_id)
    found = find_milestone([goal], goal_id, milestone_id)
    if found is None:
        raise HTTPException(status_code=404, detail="Milestone not found.")
    milestone = found[1]
    changes: dict = {}
    if body.title is not None:
        changes["title"] = body.title.strip()
    if "due_on" in body.model_fields_set:
        changes["due_on"] = body.due_on
    if body.done is not None:
        changes["done_at"] = (milestone.done_at or _now()) if body.done else None
    updated = milestone.model_copy(update=changes)
    goal = goal.model_copy(update={"milestones": [updated if m.id == milestone_id else m for m in goal.milestones]})
    store.put(goal)
    return goal


@router.delete("/goals/{goal_id}/milestones/{milestone_id}")
def delete_milestone(
    goal_id: str = Path(pattern=RECORD_ID), milestone_id: str = Path(pattern=RECORD_ID), store: GoalStore = Depends(get_goal_store)
) -> Goal:
    goal = _goal_or_404(store, goal_id)
    if find_milestone([goal], goal_id, milestone_id) is None:
        raise HTTPException(status_code=404, detail="Milestone not found.")
    goal = goal.model_copy(update={"milestones": [m for m in goal.milestones if m.id != milestone_id]})
    store.put(goal)
    return goal


@router.post("/goals/{goal_id}/suggest")
def suggest(goal_id: str = Path(pattern=RECORD_ID), store: GoalStore = Depends(get_goal_store)) -> SuggestionDraft:
    """Next-milestone ideas from Gemini. Nothing is saved until the user accepts some."""
    goal = _goal_or_404(store, goal_id)
    try:
        draft = growth.suggest_next_steps(goal)
    except model.ModelUnavailable as error:
        if error.reason == "limit_reached":
            raise HTTPException(status_code=429, detail="Today's suggestion limit is reached. Add milestones by hand.")
        raise HTTPException(status_code=503, detail="Suggestions are unavailable. Add milestones by hand.")
    if not draft.milestones:
        raise HTTPException(status_code=422, detail="No suggestions for this goal.")
    return draft


# --- Weeks ---


def _week_start(week_start: date) -> date:
    if week_start.weekday() != 0:
        raise HTTPException(status_code=422, detail="Weeks start on a Monday.")
    return week_start


@router.get("/weeks/current")
def current_week(goals: GoalStore = Depends(get_goal_store), weeks: WeekStore = Depends(get_week_store)) -> WeekView:
    start = week_start_of(datetime.now(config.LOCAL_TZ).date())
    return week_view(start, weeks.get(start), goals.all())


@router.get("/weeks/{week_start}")
def get_week(week_start: date, goals: GoalStore = Depends(get_goal_store), weeks: WeekStore = Depends(get_week_store)) -> WeekView:
    start = _week_start(week_start)
    return week_view(start, weeks.get(start), goals.all())


@router.put("/weeks/{week_start}/priorities")
def set_priorities(
    week_start: date, body: PrioritiesIn, goals: GoalStore = Depends(get_goal_store), weeks: WeekStore = Depends(get_week_store)
) -> WeekView:
    start = _week_start(week_start)
    all_goals = goals.all()
    planned = []
    for ref in body.priorities:
        found = find_milestone(all_goals, ref.goal_id, ref.milestone_id)
        if found is None:
            raise HTTPException(status_code=422, detail="A priority must be a milestone of one of your goals.")
        goal, milestone = found
        if any(p.milestone_id == milestone.id for p in planned):
            raise HTTPException(status_code=422, detail="Each milestone can be picked once.")
        planned.append(PlannedPriority(goal_id=goal.id, milestone_id=milestone.id, goal_title=goal.title, title=milestone.title))
    plan = WeekPlan(
        id=start.isoformat(),
        domain=Domain.GROWTH,
        owner=config.OWNER,
        schema_version=growth.SCHEMA_VERSION,
        provenance=Provenance.USER_ENTERED,
        created_at=_now(),
        week_start=start,
        priorities=planned,
    )
    weeks.put(plan)
    return week_view(start, plan, all_goals)
