"""Credit card settings, entered by the user: limit, statement and due days, and
EMIs someone else pays the user for. Statement and due dates and EMI
installments follow from them.

What is spent on a card comes from the CFO, which reads the card's alerts; the
statement and due days are not in those alerts. Each card has a key matching
the CFO's: "idfc" or "icici".

What is still owed on each statement is worked out only here, in `bills`, from
the amount the user saved, the payments the banks emailed (read by the CFO) and
any other payments the user typed. Every screen and reminder uses that result.
Amounts are compared in whole paise.
"""

import calendar
from datetime import date
from enum import StrEnum
from typing import Literal

from pydantic import ConfigDict, Field, model_validator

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
    other: float = Field(default=0, ge=0, le=10_000_000, multiple_of=0.01)  # paid, but not in a bank email

    @model_validator(mode="after")
    def check_paid(self):
        if self.other > self.amount or self.due_on <= self.statement_on:
            raise ValueError("Check the payment and due date.")
        return self


class Payment(StrictModel):
    """A bill payment the bank emailed, as the CFO read it."""

    model_config = ConfigDict(extra="ignore")  # part of the CFO's summary: newer CFOs may send more

    id: str = Field(min_length=1, max_length=64)
    paid_on: date
    amount_paise: int = Field(gt=0)


class Allocation(StrictModel):
    """What one emailed payment was for. Kept here, so a settled bill stays settled after the CFO drops the payment."""

    paid_on: date
    amount_paise: int
    statement_on: date | None  # None: not a payment for any of these bills
    included: bool = False  # already part of the statement's `other`, so not added again


class Card(Record, CardIn):
    revision: int = 0  # one more with every save
    statements: list[Statement] = []
    allocations: dict[str, Allocation] = {}  # by payment ID: one payment settles at most one statement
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


class Status(StrEnum):
    DUE = "due"
    PARTIAL = "partial"
    VERIFY = "verify"  # a payment was seen, but the bill amount or the payment's bill is not known
    PAID = "paid"


class BillPayment(StrictModel):
    id: str
    paid_on: date
    amount_paise: int
    use: Literal["counted", "included", "ignored", "ask"]


class Bill(StrictModel):
    statement_on: date
    due_on: date
    amount: float | None  # None until the user saves it
    other: float
    paid_paise: int
    left_paise: int | None
    excess_paise: int
    status: Status
    payments: list[BillPayment]


def _paise(rupees: float) -> int:
    return round(rupees * 100)


def _paid(card: Card, statement: Statement) -> int:
    counted = (a.amount_paise for a in card.allocations.values() if a.statement_on == statement.statement_on and not a.included)
    return _paise(statement.other) + sum(counted)


def _open(card: Card, statement: Statement) -> bool:
    return _paid(card, statement) < _paise(statement.amount)


def _shown(card: Card, today: date) -> dict[date, Statement | None]:
    """The saved statements, and the latest one even before its amount is saved."""
    latest = last_statement(card, today)
    unsaved = {latest: None} if card.due_day else {}
    return unsaved | {s.statement_on: s for s in card.statements}


def _match(card: Card, paid_on: date, today: date) -> tuple[date | None, bool]:
    """The statement a payment appears under, if any, and whether it is certainly for that one."""
    shown = _shown(card, today)
    cycle = last_statement(card, paid_on)
    earlier_open = [s.statement_on for s in card.statements if s.statement_on < cycle and _open(card, s)]
    if cycle not in shown:
        return max(earlier_open, default=None), False
    saved = shown[cycle]
    return cycle, saved is not None and paid_on > cycle and not saved.other and not earlier_open


def allocate(card: Card, payments: list[Payment], today: date) -> Card:
    """The card with every payment that is certainly for one bill recorded against it. The rest are left to the user."""
    updated = card.model_copy(deep=True)
    for payment in sorted(payments, key=lambda p: (p.paid_on, p.id)):
        statement_on, certain = _match(updated, payment.paid_on, today)
        if certain and payment.id not in updated.allocations:
            updated.allocations[payment.id] = Allocation(
                paid_on=payment.paid_on, amount_paise=payment.amount_paise, statement_on=statement_on
            )
    return updated


def settle(store, payments: dict[str, list[Payment]] | None, today: date) -> list[Card]:
    """Every card, with its certain payments recorded and saved. If another save gets in first, start again from it."""
    settled = []
    for card in store.cards():
        for _ in range(3):
            updated = allocate(card, (payments or {}).get(card.key, []), today)
            if updated == card:
                break
            updated.revision += 1
            if store.replace_card(updated, card):
                card = updated
                break
            card = next(c for c in store.cards() if c.key == card.key)
        settled.append(card)
    return settled


def problem(card: Card) -> str | None:
    """Why the card's payments cannot be right, or None."""
    for s in card.statements:
        if sum(a.amount_paise for a in card.allocations.values() if a.statement_on == s.statement_on and a.included) > _paise(s.other):
            return "The payments marked as already included come to more than the other payments you typed."
    return None


def bills(card: Card, payments: list[Payment] | None, today: date) -> list[Bill]:
    """What is owed on each statement, newest first."""
    listed: dict[date, list[BillPayment]] = {}
    for key, a in card.allocations.items():
        use = "ignored" if a.statement_on is None else "included" if a.included else "counted"
        home = a.statement_on or last_statement(card, a.paid_on)
        listed.setdefault(home, []).append(BillPayment(id=key, paid_on=a.paid_on, amount_paise=a.amount_paise, use=use))
    for p in payments or []:
        home, _ = _match(card, p.paid_on, today)
        if home and p.id not in card.allocations:
            listed.setdefault(home, []).append(BillPayment(**p.model_dump(), use="ask"))

    result = []
    for statement_on, saved in sorted(_shown(card, today).items(), reverse=True):
        seen = sorted(listed.get(statement_on, []), key=lambda p: (p.paid_on, p.id))
        paid = _paid(card, saved) if saved else 0
        left = _paise(saved.amount) - paid if saved else None
        if left is not None and left <= 0:
            status = Status.PAID
        elif any(p.use == "ask" for p in seen):
            status = Status.VERIFY
        else:
            status = Status.PARTIAL if paid else Status.DUE
        result.append(Bill(
            statement_on=statement_on, due_on=saved.due_on if saved else due_date(card, statement_on),
            amount=saved.amount if saved else None, other=saved.other if saved else 0, paid_paise=paid,
            left_paise=None if left is None else max(left, 0), excess_paise=max(-(left or 0), 0), status=status, payments=seen,
        ))
    return result


class CardView(StrictModel):
    bills: list[Bill]
    payments_known: bool  # False: the CFO could not be asked, so newer payments may be missing
    latest_due: date | None
    card: Card
    statement_on: date
    due_on: date | None
    collection: int
    emis: list[EmiStatus]
    emis_monthly: int  # installments of the EMIs still running
    emis_unbilled: int  # EMI principal still to be billed, holding part of the limit


def view(card: Card, payments: list[Payment] | None, today: date) -> CardView:
    statuses = [
        EmiStatus(name=e.name, months=e.months, billed=billed(card, e, today), installment=round(installment(e))) for e in card.emis
    ]
    statement = last_statement(card, today)
    due = due_date(card, statement)
    if due and due < today:
        statement = _on(*_next_month(statement.year, statement.month), card.statement_day)
        due = due_date(card, statement)
    return CardView(
        bills=bills(card, payments, today), payments_known=payments is not None,
        latest_due=due_date(card, last_statement(card, today)),
        card=card, statement_on=statement, due_on=due,
        collection=round(sum(installment(e) for e, _ in on_statement(card, statement))),
        emis=statuses,
        emis_monthly=sum(s.installment for s in statuses if s.billed < s.months),
        emis_unbilled=round(unbilled(card, today)),
    )
