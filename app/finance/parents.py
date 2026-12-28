"""Family entitlements and cash. Apply new entries to the last cash count.
Legacy entries already reflected in that count have no automatic cash effect.
"""

from datetime import date
from enum import StrEnum
from typing import Literal

from pydantic import Field

from app.platform.schemas import Record, StrictModel

SCHEMA_VERSION = 1


class Kind(StrEnum):
    RECEIVED = "received"  # they gave money to keep
    HOUSEHOLD = "household"  # paid for something they asked for
    GAVE_BACK = "gave_back"  # handed back to them
    DRAW = "draw"
    RESTORE = "restore"
    DIRECT = "direct"
    USED = "used"  # older entries only: listed, not counted, not accepted any more
    REPAID = "repaid"  # older entries only, as above


COUNTED = (Kind.RECEIVED, Kind.HOUSEHOLD, Kind.GAVE_BACK, Kind.DIRECT, Kind.DRAW, Kind.RESTORE)


class EntryIn(StrictModel):
    person: Literal["Parents", "Father", "Mother"] = "Parents"
    kind: Kind
    amount: int = Field(gt=0, le=10_000_000)
    happened_on: date
    note: str = Field(default="", max_length=80)


class Entry(Record, EntryIn):
    automatic: bool = False


class OnHandIn(StrictModel):
    amount: int = Field(ge=0, le=10_000_000)


class OnHand(Record, OnHandIn):
    as_of: date


class ParentsView(StrictModel):
    balances: dict[str, int]
    held: int
    on_hand: int | None  # None until the user enters it
    on_hand_on: date | None
    owed: int | None  # held less on hand, never below zero; None until on hand is entered
    entries: list[Entry]  # newest first


def _sum(entries: list[EntryIn], *kinds: Kind) -> int:
    return sum(e.amount for e in entries if e.kind in kinds)


def held(entries: list[EntryIn]) -> int:
    return _sum(entries, Kind.RECEIVED) - _sum(entries, Kind.HOUSEHOLD, Kind.GAVE_BACK, Kind.DIRECT)


def view(entries: list[Entry], on_hand: OnHand | None) -> ParentsView:
    theirs = held(entries)
    changes = [e for e in entries if e.automatic and (not on_hand or e.created_at > on_hand.created_at)]
    cash = None
    if on_hand or (entries and all(e.automatic for e in entries)):
        cash = (on_hand.amount if on_hand else 0) + _sum(changes, Kind.RECEIVED, Kind.RESTORE)
        cash -= _sum(changes, Kind.HOUSEHOLD, Kind.GAVE_BACK, Kind.DRAW)
    return ParentsView(
        balances={person: held([e for e in entries if e.person == person]) for person in ("Father", "Mother", "Parents")},
        held=theirs,
        on_hand=cash,
        on_hand_on=on_hand.as_of if on_hand else max((e.happened_on for e in changes), default=None),
        owed=max(theirs - cash, 0) if cash is not None else None,
        entries=sorted(entries, key=lambda e: (e.happened_on, e.created_at), reverse=True),
    )


def problem(entries: list[EntryIn], new: EntryIn) -> str | None:
    """Why the new entry cannot be right, or None: nothing is spent or handed back beyond what is theirs."""
    if new.kind not in COUNTED:
        return "Update how much you have instead: what you owe is worked out from it."
    theirs = held([e for e in entries if e.person == new.person])
    if new.kind in (Kind.HOUSEHOLD, Kind.GAVE_BACK, Kind.DIRECT) and new.amount > theirs:
        if new.person != "Parents":
            return f"Only ₹{theirs:,} belongs to {new.person}. Check the selected account."
        return f"₹{theirs:,} of the money is your parents'. Record only the part paid from it."
    return None
