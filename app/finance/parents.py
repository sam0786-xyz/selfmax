"""Money held for the user's parents, entered by hand.

Parents sometimes give money to keep for them. Household costs they ask for
are paid from it; anything the user takes for themselves is a loan to be put
back. Three numbers follow from the entries:

- held: what belongs to the parents (received, less household costs and what
  was handed back);
- owed: what the user has taken for themselves and not yet put back;
- with_you: what should still be on hand for them (held less owed).

Which account the money sits in is not tracked: the CFO sees the bank side.
"""

from datetime import date
from enum import StrEnum

from pydantic import Field

from app.platform.schemas import Record, StrictModel

SCHEMA_VERSION = 1


class Kind(StrEnum):
    RECEIVED = "received"  # they gave money to keep
    HOUSEHOLD = "household"  # paid for something they asked for
    USED = "used"  # taken for yourself: owed back
    REPAID = "repaid"  # put back what you took
    GAVE_BACK = "gave_back"  # handed back to them


class EntryIn(StrictModel):
    kind: Kind
    amount: int = Field(gt=0, le=10_000_000)
    happened_on: date
    note: str = Field(default="", max_length=80)


class Entry(Record, EntryIn):
    pass


class Totals(StrictModel):
    held: int
    owed: int
    with_you: int


class ParentsView(Totals):
    owed_since: date | None  # the oldest loan not yet fully put back
    entries: list[Entry]  # newest first


def _sum(entries: list[EntryIn], *kinds: Kind) -> int:
    return sum(e.amount for e in entries if e.kind in kinds)


def totals(entries: list[EntryIn]) -> Totals:
    held = _sum(entries, Kind.RECEIVED) - _sum(entries, Kind.HOUSEHOLD, Kind.GAVE_BACK)
    owed = _sum(entries, Kind.USED) - _sum(entries, Kind.REPAID)
    return Totals(held=held, owed=owed, with_you=held - owed)


def _owed_since(entries: list[EntryIn]) -> date | None:
    """Repayments clear the oldest loans first."""
    repaid = _sum(entries, Kind.REPAID)
    for loan in sorted((e for e in entries if e.kind == Kind.USED), key=lambda e: e.happened_on):
        if repaid < loan.amount:
            return loan.happened_on
        repaid -= loan.amount
    return None


def view(entries: list[Entry]) -> ParentsView:
    return ParentsView(
        **totals(entries).model_dump(),
        owed_since=_owed_since(entries),
        entries=sorted(entries, key=lambda e: (e.happened_on, e.created_at), reverse=True),
    )


def problem(entries: list[EntryIn], new: EntryIn) -> str | None:
    """Why the new entry cannot be right, or None: nothing is spent, taken, or put back beyond what there is."""
    now = totals(entries)
    if new.kind == Kind.REPAID and new.amount > now.owed:
        return f"You owe ₹{now.owed:,}. Record a repayment up to that."
    if new.kind in (Kind.HOUSEHOLD, Kind.USED, Kind.GAVE_BACK) and new.amount > now.with_you:
        return f"You have ₹{now.with_you:,} of your parents' money on hand. Record only the part paid from it."
    return None
