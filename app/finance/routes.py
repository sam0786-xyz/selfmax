import logging

from fastapi import APIRouter, Depends, HTTPException

from app.finance import client
from app.finance.client import FinanceSummary, FinanceUnavailable
from app.platform.auth import require_access

logger = logging.getLogger("selfmax")

router = APIRouter(prefix="/v1/finance", dependencies=[Depends(require_access)])


@router.get("/summary", response_model=FinanceSummary)
async def finance_summary() -> FinanceSummary:
    try:
        return await client.fetch_summary()
    except FinanceUnavailable as exc:
        logger.warning("Finance unavailable: %s", exc)
        raise HTTPException(status_code=503, detail="Finance is unavailable.")
