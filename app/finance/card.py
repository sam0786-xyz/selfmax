"""The credit card's settings, entered by the user, and its statement and due dates.

What is spent on the card comes from the CFO, which reads the card's purchase
alerts; the limit and the statement and due days are not in those alerts.
"""

import calendar
from datetime import date

from pydantic import Field

from app.platform.schemas import Record, StrictModel

SCHEMA_VERSION = 1


class CardIn(StrictModel):
    name: str = Field(min_length=1, max_length=40)
    limit: int = Field(gt=0, le=10_000_000)
    statement_day: int = Field(ge=1, le=31)  # day of the month the statement is made
    due_day: int | None = Field(default=None, ge=1, le=31)  # day of the month payment is due; None until known


class Card(Record, CardIn):
    pass


def _on(year: int, month: int, day: int) -> date:
    """That day of the month, or the month's last day if it is shorter."""
    return date(year, month, min(day, calendar.monthrange(year, month)[1]))


def _next_month(year: int, month: int) -> tuple[int, int]:
    return (year + 1, 1) if month == 12 else (year, month + 1)


def last_statement(card: CardIn, today: date) -> date:
    """The most recent statement date on or before today."""
    this_month = _on(today.year, today.month, card.statement_day)
    if this_month <= today:
        return this_month
    year, month = (today.year - 1, 12) if today.month == 1 else (today.year, today.month - 1)
    return _on(year, month, card.statement_day)


def due_date(card: CardIn, statement: date) -> date | None:
    """The first due day after the statement date."""
    if card.due_day is None:
        return None
    same_month = _on(statement.year, statement.month, card.due_day)
    return same_month if same_month > statement else _on(*_next_month(statement.year, statement.month), card.due_day)
