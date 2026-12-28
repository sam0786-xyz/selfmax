"""Client for the Personal CFO's read-only summary endpoint.

Authenticates with a Google ID token from the Cloud Run metadata server, so it
only works when deployed (or wherever a metadata server is available). Any
failure is reported as FinanceUnavailable; callers show Finance as unavailable.

Fields this version does not know are ignored, so the CFO can add a field to
contract v1 before SELFMAX is updated; their names (never values) are logged,
so a field that should not be sent is noticed.
"""

import asyncio
import json
import logging
from datetime import date
from typing import Literal

import httpx
from pydantic import AwareDatetime, BaseModel, ConfigDict, ValidationError

from app.finance.card import Payment
from app.platform import config

logger = logging.getLogger("selfmax")

METADATA_IDENTITY_URL = "http://metadata.google.internal/computeMetadata/v1/instance/service-accounts/default/identity"
METADATA_TIMEOUT_S = 2
CFO_TIMEOUT_S = 15  # a sleeping CFO needs 7 to 8 seconds to start


class FinanceUnavailable(Exception):
    pass


class _Contract(BaseModel):
    model_config = ConfigDict(extra="ignore")


class CardSummary(_Contract):
    """Credit card totals from the card's alerts. Card purchases are not in spending_by_category."""

    key: str = "idfc"  # which card; CFOs before several cards sent only the IDFC card
    available_limit: int  # from the newest alert
    available_limit_at: AwareDatetime  # when that alert's purchase happened
    spent_this_month: int
    tracking_since: AwareDatetime  # the oldest alert the CFO has read: earlier purchases are unknown
    total_limit: int | None = None  # if the bank states it in its alerts
    last_payment_on: date | None = None  # the newest bill payment the bank emailed, if it emails them
    last_payment_amount: int | None = None


class DailyBalance(_Contract):
    date: date
    balance: int


class FinanceSummary(_Contract):
    """Contract v1 of GET /v1/selfmax/finance-summary (see docs/ARCHITECTURE.md)."""

    schema_version: Literal[1]
    current_balance: int
    days_left: int
    month: str
    spending_by_category: dict[str, int]
    spending_complete: bool
    personal_spending_by_category: dict[str, int] | None = None
    income_received: int | None = None
    reimbursements_due: int | None = None
    pending_review_count: int
    data_updated_at: AwareDatetime | None
    card: CardSummary | None = None  # added within v1: the IDFC card; absent from CFOs that do not read card alerts
    card_payments: dict[str, list[Payment]] | None = None  # emailed bill payments by card; None from CFOs that do not send them
    cards: list[CardSummary] = []  # added within v1: every card with an alert read
    balance_history: list[DailyBalance] = []  # added within v1: end-of-day balances for the last 30 days, oldest first

    def all_cards(self) -> list[CardSummary]:
        """Every card, from a CFO that sends `cards` or an older one that sends only `card`."""
        return self.cards or ([self.card] if self.card else [])


_shared: asyncio.Task | None = None


async def fetch_summary(transport: httpx.AsyncBaseTransport | None = None) -> FinanceSummary:
    """The CFO's summary. Callers that ask while a request is running share it; nothing is kept once it is done."""
    global _shared
    if _shared is None or _shared.done():
        _shared = asyncio.create_task(_fetch(transport))
    return await asyncio.shield(_shared)  # a caller that gives up does not stop it for the others


async def _fetch(transport: httpx.AsyncBaseTransport | None) -> FinanceSummary:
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
            summary = FinanceSummary.model_validate_json(response.content)
    except (httpx.HTTPError, ValidationError) as exc:
        # Exception type and status only: never response bodies or tokens.
        status = getattr(getattr(exc, "response", None), "status_code", None)
        raise FinanceUnavailable(f"{type(exc).__name__}{f' {status}' if status else ''}") from exc
    unknown = _unknown_fields(json.loads(response.content))
    if unknown:
        logger.warning("CFO summary has fields this version ignores: %s", ", ".join(unknown))
    return summary


def _unknown_fields(data: dict) -> list[str]:
    unknown = sorted(set(data) - FinanceSummary.model_fields.keys())
    if isinstance(data.get("card"), dict):
        unknown += sorted(f"card.{name}" for name in set(data["card"]) - CardSummary.model_fields.keys())
    return unknown
