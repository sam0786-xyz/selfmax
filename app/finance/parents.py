"""Money held for the user's parents, entered by hand.

Parents sometimes give money to keep for them. Household costs they ask for
are paid from it, and some is handed back. Two numbers follow:

- held: what belongs to the parents (received, less household costs and what
  was handed back), from the entries;
- on hand: what the user says they have of it right now, one amount they update.

What the user has to put back is held less on hand. Entries of the older
"used" and "repaid" kinds are still listed but no longer counted: the amount on
hand replaces them. Which account the money sits in is not tracked: the CFO
sees the bank side.
"""

from datetime import date
from enum import StrEnum

from pydantic import Field

from app.platform.schemas import Record, StrictModel

SCHEMA_VERSION = 1


class Kind(StrEnum):
    RECEIVED = "received"  # they gave money to keep
    HOUSEHOLD = "household"  # paid for something they asked for
    GAVE_BACK = "gave_back"  # handed back to them
    USED = "used"  # older entries only: listed, not counted, not accepted any more
    REPAID = "repaid"  # older entries only, as above


COUNTED = (Kind.RECEIVED, Kind.HOUSEHOLD, Kind.GAVE_BACK)


class EntryIn(StrictModel):
    kind: Kind
    amount: int = Field(gt=0, le=10_000_000)
    happened_on: date
    note: str = Field(default="", max_length=80)


class Entry(Record, EntryIn):
    pass


class OnHandIn(StrictModel):
    amount: int = Field(ge=0, le=10_000_000)


class OnHand(Record, OnHandIn):
    as_of: date


class ParentsView(StrictModel):
    held: int
    on_hand: int | None  # None until the user enters it
    on_hand_on: date | None
    owed: int | None  # held less on hand, never below zero; None until on hand is entered
    entries: list[Entry]  # newest first


def _sum(entries: list[EntryIn], *kinds: Kind) -> int:
    return sum(e.amount for e in entries if e.kind in kinds)


def held(entries: list[EntryIn]) -> int:
    return _sum(entries, Kind.RECEIVED) - _sum(entries, Kind.HOUSEHOLD, Kind.GAVE_BACK)


def view(entries: list[Entry], on_hand: OnHand | None) -> ParentsView:
    theirs = held(entries)
    return ParentsView(
        held=theirs,
        on_hand=on_hand.amount if on_hand else None,
        on_hand_on=on_hand.as_of if on_hand else None,
        owed=max(theirs - on_hand.amount, 0) if on_hand else None,
        entries=sorted(entries, key=lambda e: (e.happened_on, e.created_at), reverse=True),
    )


def problem(entries: list[EntryIn], new: EntryIn) -> str | None:
    """Why the new entry cannot be right, or None: nothing is spent or handed back beyond what is theirs."""
    if new.kind not in COUNTED:
        return "Update how much you have instead: what you owe is worked out from it."
    theirs = held(entries)
    if new.kind != Kind.RECEIVED and new.amount > theirs:
        return f"₹{theirs:,} of the money is your parents'. Record only the part paid from it."
    return None
