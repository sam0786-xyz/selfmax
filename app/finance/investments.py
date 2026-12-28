"""Investment holdings (stocks and ETFs, mutual funds, fixed deposits) and their value.

Each holding keeps its current position and changes since initial entry. Prices come from the last known official end-of-day
price, or a price the user entered, whichever is newer. Fixed deposit values
are estimates from the rate, assuming quarterly compounding.
"""

from datetime import date
from enum import StrEnum
from typing import Annotated, Literal, Self

from pydantic import AwareDatetime, Field, TypeAdapter, model_validator

from app.platform.schemas import Record, StrictModel

SCHEMA_VERSION = 1


class Kind(StrEnum):
    STOCK = "stock"
    FUND = "fund"
    DEPOSIT = "fd"


class ManualPrice(StrictModel):
    """A price the user entered, for when the official one is missing or late."""

    manual_price: float | None = Field(default=None, gt=0, le=10_000_000)
    manual_price_on: date | None = None

    @model_validator(mode="after")
    def both_or_neither(self) -> Self:
        if (self.manual_price is None) != (self.manual_price_on is None):
            raise ValueError("Give both the manual price and its date, or neither.")
        return self


class StockIn(ManualPrice):
    kind: Literal[Kind.STOCK]
    symbol: str = Field(pattern=r"^[A-Z0-9&-]{1,20}$")  # NSE symbol
    name: str = Field(min_length=1, max_length=80)
    quantity: float = Field(gt=0, le=10_000_000)
    avg_price: float = Field(gt=0, le=10_000_000)


class FundIn(ManualPrice):
    kind: Literal[Kind.FUND]
    scheme_code: str = Field(pattern=r"^\d{3,7}$")  # AMFI scheme code: fixes the plan (Direct or Regular) and option
    name: str = Field(min_length=1, max_length=120)
    invested: float = Field(gt=0, le=100_000_000)
    units: float | None = Field(default=None, gt=0, le=100_000_000)  # unknown until allotted


class DepositIn(StrictModel):
    kind: Literal[Kind.DEPOSIT]
    name: str = Field(min_length=1, max_length=80)  # the bank, or a label
    principal: float = Field(gt=0, le=100_000_000)
    rate: float = Field(gt=0, le=20)  # % a year
    start_date: date
    maturity_date: date
    interest_paid_out: bool = False  # True when interest is paid out rather than added to the deposit

    @model_validator(mode="after")
    def matures_after_start(self) -> Self:
        if self.maturity_date <= self.start_date:
            raise ValueError("The maturity date must be after the start date.")
        return self


HoldingIn = Annotated[StockIn | FundIn | DepositIn, Field(discriminator="kind")]


class TradeIn(StrictModel):
    side: Literal["buy", "sell", "snapshot"]
    day: date
    quantity: float = Field(gt=0, le=100_000_000, allow_inf_nan=False)
    price: float = Field(gt=0, le=100_000_000, allow_inf_nan=False)  # snapshots use average price or total fund cost
    fees: float = Field(default=0, ge=0, le=10_000_000, allow_inf_nan=False)
    revision: int = Field(ge=0)


class Trade(TradeIn):
    previous_quantity: float | None
    previous_cost: float
    realised: float | None = None
    proceeds: float | None = None


class Stock(Record, StockIn):
    quantity: float = Field(ge=0, le=10_000_000)
    trades: list[Trade] = []


class Fund(Record, FundIn):
    invested: float = Field(ge=0, le=100_000_000)
    units: float | None = Field(default=None, ge=0, le=100_000_000)
    trades: list[Trade] = []


def trade(holding: Stock | Fund, change: TradeIn, today: date) -> Stock | Fund:
    stock = isinstance(holding, Stock)
    qty = holding.quantity if stock else holding.units
    cost = holding.avg_price if stock else holding.invested
    if change.revision != len(holding.trades):
        raise ValueError("The holding changed. Refresh before saving.")
    if change.day > today or (holding.trades and change.day < holding.trades[-1].day):
        raise ValueError("Enter trades in date order, up to today.")
    item = Trade(**change.model_dump(), previous_quantity=qty, previous_cost=cost)
    if change.side == "snapshot":
        if (change.quantity, change.price) == (qty, cost):
            raise ValueError("This position is already up to date.")
        quantity, basis = change.quantity, change.price
    else:
        if qty is None:
            raise ValueError("Enter the existing units first.")
        average = cost if stock else cost / qty if qty else 0
        gross = change.price * change.quantity
        if change.side == "sell":
            if change.quantity > qty or change.fees > gross:
                raise ValueError("Check the units sold and charges.")
            quantity = round(qty - change.quantity, 8)
            basis = average if stock else round(average * quantity, 2)
            item.proceeds = round(gross - change.fees, 2)
            item.realised = round(item.proceeds - average * change.quantity, 2)
        else:
            quantity = round(qty + change.quantity, 8)
            total = average * qty + gross + change.fees
            basis = round(total / quantity, 8) if stock else round(total, 2)
    values = dict(quantity=quantity, avg_price=basis) if stock else dict(units=quantity, invested=basis)
    return type(holding).model_validate({**holding.model_dump(), **values, "trades": [*holding.trades, item]})


class Deposit(Record, DepositIn):
    pass


Holding = Annotated[Stock | Fund | Deposit, Field(discriminator="kind")]
HOLDING = TypeAdapter(Holding)


def market_key(holding: HoldingIn) -> str | None:
    """The key of the holding's official price, if it has one. Stocks are keyed by NSE symbol, whichever
    exchange's price is used: BSE uses the same symbol for most stocks, and one it does not is left unpriced."""
    if isinstance(holding, StockIn):
        return f"nse:{holding.symbol}"
    if isinstance(holding, FundIn):
        return f"amfi:{holding.scheme_code}"
    return None


class Price(StrictModel):
    price: float
    as_of: date
    source: Literal["nse", "bse", "amfi", "manual"]


class PriceCache(StrictModel):
    """The last official price of each held instrument, kept so a failed download still shows a value."""

    updated_at: AwareDatetime
    prices: dict[str, Price]


class HoldingValue(StrictModel):
    holding: Holding
    invested: float
    price: Price | None  # None for deposits, and before any price is known
    value: float | None  # None when it cannot be worked out yet (no price, or fund units not entered)
    gain: float | None
    gain_pct: float | None
    maturity_value: float | None = None  # deposits only
    estimated: bool = False  # deposits: worked out from the rate, not reported by the bank


class Allocation(StrictModel):
    kind: Kind
    value: float
    share: float


class Portfolio(StrictModel):
    holdings: list[HoldingValue]
    closed: list[Stock | Fund] = []
    realised: float = 0
    invested: float
    value: float  # holdings without a value count at what was invested
    gain: float
    gain_pct: float | None
    unvalued: int  # holdings counted at what was invested
    allocation: list[Allocation]


def deposit_value(deposit: DepositIn, on: date) -> float:
    """Principal plus interest so far, compounded quarterly; interest that is paid out is not added."""
    if deposit.interest_paid_out:
        return deposit.principal
    end = min(max(on, deposit.start_date), deposit.maturity_date)
    years = (end - deposit.start_date).days / 365
    return round(deposit.principal * (1 + deposit.rate / 400) ** (4 * years), 2)


def _price(holding: Stock | Fund, market: Price | None) -> Price | None:
    manual = (
        Price(price=holding.manual_price, as_of=holding.manual_price_on, source="manual")
        if holding.manual_price is not None and holding.manual_price_on is not None
        else None
    )
    if market is None or (manual is not None and manual.as_of >= market.as_of):
        return manual
    return market


def _gain(value: float | None, invested: float) -> tuple[float | None, float | None]:
    if value is None:
        return None, None
    return round(value - invested, 2), round((value - invested) / invested * 100, 2)


def value_holding(holding: Stock | Fund | Deposit, prices: dict[str, Price], today: date) -> HoldingValue:
    if isinstance(holding, Deposit):
        value = deposit_value(holding, today)
        return HoldingValue(
            holding=holding,
            invested=holding.principal,
            price=None,
            value=value,
            gain=_gain(value, holding.principal)[0],
            gain_pct=_gain(value, holding.principal)[1],
            maturity_value=deposit_value(holding, holding.maturity_date),
            estimated=True,
        )
    price = _price(holding, prices.get(market_key(holding) or ""))
    if isinstance(holding, Stock):
        invested = round(holding.quantity * holding.avg_price, 2)
        value = round(holding.quantity * price.price, 2) if price else None
    else:
        invested = holding.invested
        value = round(holding.units * price.price, 2) if price and holding.units else None
    gain, gain_pct = _gain(value, invested)
    return HoldingValue(holding=holding, invested=invested, price=price, value=value, gain=gain, gain_pct=gain_pct)


def portfolio(holdings: list[Stock | Fund | Deposit], prices: dict[str, Price], today: date) -> Portfolio:
    order = {Kind.STOCK: 0, Kind.FUND: 1, Kind.DEPOSIT: 2}
    closed = [h for h in holdings if (isinstance(h, Stock) and h.quantity == 0) or (isinstance(h, Fund) and h.units == 0)]
    realised = sum(t.realised or 0 for h in holdings if isinstance(h, Stock | Fund) for t in h.trades)
    active = (value_holding(h, prices, today) for h in holdings if h not in closed)
    values = sorted(active, key=lambda v: (order[v.holding.kind], v.holding.name.lower()))
    invested = round(sum(v.invested for v in values), 2)
    total = round(sum(v.value if v.value is not None else v.invested for v in values), 2)
    by_kind: dict[Kind, float] = {}
    for v in values:
        by_kind[v.holding.kind] = by_kind.get(v.holding.kind, 0) + (v.value if v.value is not None else v.invested)
    gain, gain_pct = _gain(total, invested) if invested else (0.0, None)
    return Portfolio(
        holdings=values,
        closed=closed,
        realised=round(realised, 2),
        invested=invested,
        value=total,
        gain=gain or 0.0,
        gain_pct=gain_pct,
        unvalued=sum(1 for v in values if v.value is None),
        allocation=[Allocation(kind=k, value=round(v, 2), share=round(v / total, 3)) for k, v in by_kind.items() if total > 0],
    )
