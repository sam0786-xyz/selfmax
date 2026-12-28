"""Credit card settings, entered by the user: limit, statement and due days, and
EMIs someone else pays the user for. Statement and due dates and EMI
installments follow from them.

What is spent on a card comes from the CFO, which reads the card's alerts; the
statement and due days are not in those alerts. Each card has a key matching
the CFO's: "idfc" or "icici".
"""

import calendar
from datetime import date
from typing import Literal

from pydantic import Field, model_validator

from app.platform.schemas import Record, StrictModel

SCHEMA_VERSION = 1


CardKey = Literal["idfc", "icici"]


class Emi(StrictModel):
    """A purchase turned into monthly installments that someone else pays the user for."""

    name: str = Field(min_length=1, max_length=40)
    amount: int = Field(gt=0, le=10_000_000)  # the purchase amount turned into EMIs
    months: int = Field(ge=1, le=60)
    booked_on: date


class CardIn(StrictModel):
    name: str = Field(min_length=1, max_length=40)
    limit: int = Field(gt=0, le=10_000_000)
    statement_day: int = Field(ge=1, le=31)  # day of the month the statement is made
    due_day: int | None = Field(default=None, ge=1, le=31)  # day of the month payment is due; None until known
    emis: list[Emi] = Field(default_factory=list, max_length=10)


class Statement(StrictModel):
    statement_on: date
    due_on: date
    amount: float = Field(ge=0, le=10_000_000, multiple_of=0.01)
    paid: float = Field(ge=0, le=10_000_000, multiple_of=0.01)

    @model_validator(mode="after")
    def check_paid(self):
        if self.paid > self.amount or self.due_on <= self.statement_on:
            raise ValueError("Check the payment and due date.")
        return self


class Card(Record, CardIn):
    statements: list[Statement] = []
    key: CardKey = "idfc"  # saved before there were several cards: the IDFC card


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


def statements_between(card: CardIn, after: date, until: date) -> int:
    """How many statements are made after one date, up to and including another."""
    count, year, month = 0, after.year, after.month
    while (year, month) <= (until.year, until.month):
        if after < _on(year, month, card.statement_day) <= until:
            count += 1
        year, month = _next_month(year, month)
    return count


def installment(emi: Emi) -> float:
    """The monthly principal. Interest and GST, if any, are billed on top and are not known here."""
    return emi.amount / emi.months


def billed(card: CardIn, emi: Emi, today: date) -> int:
    """Installments billed so far: one on each statement after the EMI was booked."""
    return min(emi.months, statements_between(card, emi.booked_on, today))


def unbilled(card: CardIn, today: date) -> float:
    """EMI principal still to be billed: it holds that much of the card's limit."""
    return sum(installment(e) * (e.months - billed(card, e, today)) for e in card.emis)


def on_statement(card: CardIn, statement: date) -> list[tuple[Emi, int]]:
    """Each EMI billed on that statement, with its installment number."""
    numbers = [(e, statements_between(card, e.booked_on, statement)) for e in card.emis]
    return [(e, n) for e, n in numbers if 1 <= n <= e.months]


class EmiStatus(StrictModel):
    name: str
    months: int
    billed: int  # installments billed so far
    installment: int  # monthly principal, rounded


class CardView(StrictModel):
    latest_statement: date
    latest_due: date | None
    card: Card
    statement_on: date
    due_on: date | None
    collection: int
    emis: list[EmiStatus]
    emis_monthly: int  # installments of the EMIs still running
    emis_unbilled: int  # EMI principal still to be billed, holding part of the limit


def view(card: Card, today: date) -> CardView:
    statuses = [
        EmiStatus(name=e.name, months=e.months, billed=billed(card, e, today), installment=round(installment(e))) for e in card.emis
    ]
    statement = last_statement(card, today)
    due = due_date(card, statement)
    if due and due < today:
        statement = _on(*_next_month(statement.year, statement.month), card.statement_day)
        due = due_date(card, statement)
    return CardView(
        latest_statement=last_statement(card, today), latest_due=due_date(card, last_statement(card, today)),
        card=card, statement_on=statement, due_on=due,
        collection=round(sum(installment(e) for e, _ in on_statement(card, statement))),
        emis=statuses,
        emis_monthly=sum(s.installment for s in statuses if s.billed < s.months),
        emis_unbilled=round(unbilled(card, today)),
    )
