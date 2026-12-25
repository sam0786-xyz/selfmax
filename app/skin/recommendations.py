"""Skin recommendations, from fixed rules over the user's routines, routine logs, and check-ins.
No model, no photos, and nothing that reads as a diagnosis."""

from datetime import date, datetime, timedelta

from app.platform.recommendations import review
from app.platform.schemas import Domain, Evidence, Priority, Recommendation
from app.skin import conflicts
from app.skin.conflicts import Conflict
from app.skin.observations import Observation
from app.skin.routines import RoutineLog, RoutineName, Routines
from app.skin.store import get_skin_store

GAP_DAYS = 3  # a routine with steps, not logged for this many days
CHECKIN_DAYS = 7  # no check-in for this many days, once the user has done one
REACTION_DAYS = 30  # a product suspected in 2 or more reactions within this many days


def current(today: date, now: datetime) -> list[Recommendation]:
    store = get_skin_store()
    since = today - timedelta(days=60)
    routines = store.routines()
    routine_recs = propose(routines, store.logs_since(since), today, now)
    conflict_recs = propose_conflicts(conflicts.find(routines, store.products()), now)
    return routine_recs + conflict_recs + propose_checkins(store.observations_since(since), today, now)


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
        missed = sum(any(not step.days or (last + timedelta(days=i)).weekday() in step.days for step in routines.steps(routine))
                     for i in range(1, days + 1))
        if missed < GAP_DAYS:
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


def propose_checkins(observations: list[Observation], today: date, now: datetime) -> list[Recommendation]:
    recommendations = []
    if observations:
        last = max(o.observed_on for o in observations)
        days = (today - last).days
        if days >= CHECKIN_DAYS:
            recommendations.append(
                review(
                    Domain.SKIN,
                    f"skin.checkin:{last}",
                    f"Skin check-in: last one {days} days ago",
                    "A quick check-in (overall, any concerns, a note) keeps your comparisons meaningful.",
                    f"Your last skin check-in was on {last.strftime('%d %b')}; comparisons need regular check-ins.",
                    [Evidence(source=f"skin/observations/{last}", description="Last check-in")],
                    now,
                )
            )

    reactions: dict[str, list[Observation]] = {}
    for o in sorted(observations, key=lambda o: o.observed_on):
        if o.reaction and (today - o.observed_on).days < REACTION_DAYS:
            for suspect in o.suspects:
                reactions.setdefault(suspect.product_id, []).append(o)
    for product_id, found in reactions.items():
        if len(found) < 2:
            continue
        name = next(s.name for s in found[-1].suspects if s.product_id == product_id)
        dates = ", ".join(o.observed_on.strftime("%d %b") for o in found)
        recommendations.append(
            review(
                Domain.SKIN,
                f"skin.reaction:{product_id}:{found[0].observed_on}",
                f"Possible reaction to {name}",
                f"You suspected it in {len(found)} reactions since {found[0].observed_on.strftime('%d %b')}. "
                "Consider pausing it and noting whether the reactions stop. "
                "If a reaction is severe, spreads, or does not settle, see a dermatologist.",
                f"Reactions recorded on {dates} list it as a suspect. This is a pattern in your notes, not a diagnosis.",
                [Evidence(source=f"skin/observations/{o.observed_on}", description=f"Reaction on {o.observed_on:%d %b}") for o in found],
                now,
                priority=Priority.HIGH,
            )
        )
    return recommendations


def propose_conflicts(found: list[Conflict], now: datetime) -> list[Recommendation]:
    recommendations = []
    for c in found:
        first, second = c.products
        where = f"{c.routine.value} routine, {conflicts.days_text(c.days)}"
        recommendations.append(
            review(
                Domain.SKIN,
                f"skin.conflict:{c.rule}:{c.routine.value}:{':'.join(c.product_ids)}",
                f"Possible conflict: {first} + {second}",
                f"{c.title} in your {where}. {c.advice}",
                f"{c.why} Evidence: {c.evidence}. This is a general caution, not a diagnosis; a dermatologist's advice comes first.",
                [Evidence(source=f"skin/routines/{c.routine.value}", description=f"{first} and {second}: {where}")],
                now,
            )
        )
    return recommendations
