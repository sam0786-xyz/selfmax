"""The monthly income plan: what the user expects to receive each month (salary,
family support, ...), entered by hand. The CFO tracks what is spent."""

from pydantic import Field

from app.platform.schemas import Record, StrictModel

SCHEMA_VERSION = 1


class Source(StrictModel):
    name: str = Field(min_length=1, max_length=40)
    amount: int = Field(ge=0, le=10_000_000)  # rupees a month


class IncomeIn(StrictModel):
    sources: list[Source] = Field(max_length=10)


class Income(Record):
    sources: list[Source]


class IncomeView(StrictModel):
    sources: list[Source]
    total: int


def view(income: Income | None) -> IncomeView:
    sources = income.sources if income else []
    return IncomeView(sources=sources, total=sum(s.amount for s in sources))

