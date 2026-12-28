"""The daily overview: recommendations from every agent, and which agents answered.

This sits above the domain modules and calls only their public functions. Each
agent is asked separately, so one that fails is reported as unavailable while
the others still show.
"""

import asyncio
import logging
from collections.abc import Awaitable
from datetime import date, datetime

from fastapi import APIRouter, Depends
from fastapi.concurrency import run_in_threadpool

from app.body import recommendations as body
from app.finance import recommendations as finance
from app.growth import recommendations as growth
from app.platform import config
from app.platform.auth import require_access
from app.platform.recommendations import RecommendationStore, get_recommendation_store, sync
from app.platform.schemas import Domain, Health, HealthStatus, Recommendation, StrictModel
from app.skin import recommendations as skin

logger = logging.getLogger("selfmax")

AGENT_TIMEOUT_S = 20  # longer than the CFO may take to answer when it has to start first

router = APIRouter(dependencies=[Depends(require_access)])


class Today(StrictModel):
    date: date
    recommendations: list[Recommendation]
    agents: list[Health]


async def _ask(agent: Domain, proposals: Awaitable[list[Recommendation]], now: datetime) -> tuple[Health, list[Recommendation]]:
    try:
        found = await asyncio.wait_for(proposals, AGENT_TIMEOUT_S)
        return Health(domain=agent, status=HealthStatus.OK, checked_at=now), found
    except Exception as error:
        logger.warning("Agent %s unavailable: %s", agent, type(error).__name__)
        return Health(domain=agent, status=HealthStatus.DOWN, checked_at=now), []


@router.get("/v1/today")
async def get_today(store: RecommendationStore = Depends(get_recommendation_store)) -> Today:
    now = datetime.now(config.LOCAL_TZ)
    today = now.date()
    answers = await asyncio.gather(
        _ask(Domain.FINANCE, finance.current(today, now), now),
        _ask(Domain.BODY, run_in_threadpool(body.current, today, now), now),
        _ask(Domain.GROWTH, run_in_threadpool(growth.current, today, now), now),
        _ask(Domain.SKIN, run_in_threadpool(skin.current, today, now), now),
    )
    proposed = [recommendation for _, found in answers for recommendation in found]
    visible = await run_in_threadpool(sync, store, proposed, now)
    return Today(date=today, recommendations=visible, agents=[health for health, _ in answers])
