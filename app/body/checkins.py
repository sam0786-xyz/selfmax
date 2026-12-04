"""Weekly progress check-ins: bodyweight, waist, a note, and whether the progress photos
were taken. The photos themselves stay in a private Apple Photos album; SELFMAX stores
only the date and these fields, so week-to-week changes can guide training loads."""

from datetime import date
from typing import Self

from pydantic import Field, model_validator

from app.platform.schemas import Record, StrictModel

SCHEMA_VERSION = 1
DUE_DAYS = 7  # a check-in is due a week after the last one


class CheckInIn(StrictModel):
    checked_on: date
    weight_kg: float | None = Field(default=None, ge=20, le=300)
    waist_cm: float | None = Field(default=None, ge=40, le=250)
    photos_taken: bool = False
    notes: str | None = Field(default=None, max_length=500)

    @model_validator(mode="after")
    def has_something(self) -> Self:
        if self.weight_kg is None and self.waist_cm is None and not self.photos_taken and not (self.notes or "").strip():
            raise ValueError("Enter your weight, waist, a note, or tick that you took the photos.")
        return self


class CheckIn(Record):
    checked_on: date
    weight_kg: float | None = Field(default=None, ge=20, le=300)
    waist_cm: float | None = Field(default=None, ge=40, le=250)
    photos_taken: bool = False
    notes: str | None = Field(default=None, max_length=500)
