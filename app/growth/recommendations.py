"""Growth recommendations, from fixed rules over the user's goals and weekly
priorities. Each connects to an explicit goal or week; no model is involved."""

from datetime import date, datetime, timedelta

from app.growth.goals import Goal, GoalStatus, WeekPlan, find_milestone, local_date, week_start_of
from app.growth.store import get_goal_store, get_week_store
from app.platform.recommendations import review
from app.platform.schemas import Domain, Evidence, Recommendation

STALL_DAYS = 14  # an active goal with no milestone finished for this long
NO_OPEN_MILESTONES = "It has no open milestones: add the next one, or mark the goal done."


def current(today: date, now: datetime) -> list[Recommendation]:
    start = week_start_of(today)
    weeks = get_week_store()
    return propose(get_goal_store().all(), weeks.get(start), weeks.get(start - timedelta(days=7)), today, now)


def propose(goals: list[Goal], this_week: WeekPlan | None, last_week: WeekPlan | None, today: date, now: datetime) -> list[Recommendation]:
    active = [g for g in goals if g.status == GoalStatus.ACTIVE]
    return _plan_week(active, goals, this_week, last_week, today, now) + _overdue(active, today, now) + _stalled(active, today, now)


def _plan_week(active, goals, this_week, last_week, today, now) -> list[Recommendation]:
    if (this_week and this_week.priorities) or not any(not m.done_at for g in active for m in g.milestones):
        return []
    start = week_start_of(today)
    summary = "Choose up to 3 milestones to focus on this week."
    rationale = "Picking a few priorities each week keeps goals moving."
    if last_week and last_week.priorities:
        unfinished = [
            p for p in last_week.priorities if not ((found := find_milestone(goals, p.goal_id, p.milestone_id)) and found[1].done_at)
        ]
        done = len(last_week.priorities) - len(unfinished)
        rationale = f"Last week you finished {done} of {len(last_week.priorities)} priorities."
        if unfinished:
            summary += " Unfinished from last week: " + "; ".join(p.title for p in unfinished) + ". Carry them over or drop them."
    return [
        review(
            Domain.GROWTH,
            f"growth.plan_week:{start}",
            "Pick this week's priorities",
            summary,
            rationale,
            [Evidence(source=f"growth/weeks/{start}", description=f"Week of {start.strftime('%d %b')}")],
            now,
        )
    ]


def _overdue(active, today, now) -> list[Recommendation]:
    return [
        review(
            Domain.GROWTH,
            f"growth.overdue:{m.id}:{m.due_on}",
            f"Overdue: {m.title}",
            f"For {goal.title}, due {m.due_on.strftime('%d %b')}. Finish it, move the date, or drop it.",
            "Open milestones past their due date.",
            [Evidence(source=f"growth/goals/{goal.id}", description=goal.title)],
            now,
        )
        for goal in active
        for m in goal.milestones
        if not m.done_at and m.due_on and m.due_on < today
    ]


def _stalled(active, today, now) -> list[Recommendation]:
    recommendations = []
    for goal in active:
        finished = [local_date(m.done_at) for m in goal.milestones if m.done_at]
        last_activity = max([local_date(goal.created_at), *finished])
        days = (today - last_activity).days
        if days < STALL_DAYS:
            continue
        next_open = next((m for m in goal.milestones if not m.done_at), None)
        recommendations.append(
            review(
                Domain.GROWTH,
                f"growth.stalled:{goal.id}:{last_activity}",
                f"{goal.title}: no progress for {days} days",
                f"Next milestone: {next_open.title}." if next_open else NO_OPEN_MILESTONES,
                f"No milestone of this goal has been finished since {last_activity.strftime('%d %b')}.",
                [Evidence(source=f"growth/goals/{goal.id}", description=goal.title)],
                now,
            )
        )
    return recommendations
