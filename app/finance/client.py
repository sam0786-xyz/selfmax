"""Client for the Personal CFO's read-only summary endpoint.

Authenticates with a Google ID token from the Cloud Run metadata server, so it
only works when deployed (or wherever a metadata server is available). Any
failure is reported as FinanceUnavailable; callers show Finance as unavailable.
"""

from typing import Literal

import httpx
from pydantic import AwareDatetime, ValidationError

from app.platform import config
from app.platform.schemas import StrictModel

METADATA_IDENTITY_URL = "http://metadata.google.internal/computeMetadata/v1/instance/service-accounts/default/identity"
METADATA_TIMEOUT_S = 2
CFO_TIMEOUT_S = 5


class FinanceUnavailable(Exception):
    pass


class CardSummary(StrictModel):
    """Credit card totals from the card's purchase alerts. Card purchases are not in spending_by_category."""

    available_limit: int  # from the newest alert
    available_limit_at: AwareDatetime  # when that alert's purchase happened
    spent_this_month: int
    tracking_since: AwareDatetime  # the oldest alert the CFO has read: earlier purchases are unknown


class FinanceSummary(StrictModel):
    """Contract v1 of GET /v1/selfmax/finance-summary (see docs/ARCHITECTURE.md)."""

    schema_version: Literal[1]
    current_balance: int
    days_left: int
    month: str
    spending_by_category: dict[str, int]
    spending_complete: bool
    pending_review_count: int
    data_updated_at: AwareDatetime | None
    card: CardSummary | None = None  # added within v1: absent from CFOs that do not read card alerts


async def fetch_summary(transport: httpx.AsyncBaseTransport | None = None) -> FinanceSummary:
    if not config.CFO_BASE_URL or not config.CFO_AUDIENCE:
        raise FinanceUnavailable("CFO integration is not configured")
    try:
        async with httpx.AsyncClient(transport=transport) as client:
            token_response = await client.get(
                METADATA_IDENTITY_URL,
                params={"audience": config.CFO_AUDIENCE, "format": "full"},
                headers={"Metadata-Flavor": "Google"},
                timeout=METADATA_TIMEOUT_S,
            )
            token_response.raise_for_status()
            response = await client.get(
                f"{config.CFO_BASE_URL.rstrip('/')}/v1/selfmax/finance-summary",
                headers={"Authorization": f"Bearer {token_response.text.strip()}"},
                timeout=CFO_TIMEOUT_S,
            )
            response.raise_for_status()
            return FinanceSummary.model_validate_json(response.content)
    except (httpx.HTTPError, ValidationError) as exc:
        # Exception type and status only: never response bodies or tokens.
        status = getattr(getattr(exc, "response", None), "status_code", None)
        raise FinanceUnavailable(f"{type(exc).__name__}{f' {status}' if status else ''}") from exc
