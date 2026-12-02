"""Skin recommendations, from a fixed rule over the user's routine logs. No model,
no photos, and nothing that reads as a diagnosis."""

from datetime import date, datetime, timedelta

from app.platform.recommendations import review
from app.platform.schemas import Domain, Evidence, Recommendation
from app.skin.routines import RoutineLog, RoutineName, Routines
from app.skin.store import get_skin_store

GAP_DAYS = 3  # a routine with steps, not logged for this many days


def current(today: date, now: datetime) -> list[Recommendation]:
    store = get_skin_store()
    return propose(store.routines(), store.logs_since(today - timedelta(days=60)), today, now)


def propose(routines: Routines, logs: list[RoutineLog], today: date, now: datetime) -> list[Recommendation]:
    recommendations = []
    for routine in RoutineName:
        if not routines.steps(routine):
            continue
        dates = [log.logged_on for log in logs if log.routine == routine]
        if not dates:
            continue  # never logged: nothing to compare against yet
        last = max(dates)
        days = (today - last).days
        if days < GAP_DAYS:
            continue
        name = routine.value.capitalize()
        recommendations.append(
            review(
                Domain.SKIN,
                f"skin.routine_gap:{routine.value}:{last}",
                f"{name} routine: not logged for {days} days",
                f"Last logged on {last.strftime('%d %b')}. Log it after you do it, or change the routine if it no longer fits.",
                f"No {routine.value} routine has been logged since {last.strftime('%d %b')}.",
                [Evidence(source=f"skin/logs/{last}", description=f"Last {routine.value} routine")],
                now,
            )
        )
    return recommendations
