"""Finance API: the CFO summary, the income plan, credit card settings, money held for parents, and investment holdings."""

import logging
import uuid
from datetime import UTC, date, datetime

from fastapi import APIRouter, Depends, HTTPException, Path, Query

from app.finance import card as cards
from app.finance import client, investments, parents, prices
from app.finance import income as plan
from app.finance.card import Card, CardIn, CardKey, CardView
from app.finance.client import FinanceSummary, FinanceUnavailable
from app.finance.income import Income, IncomeIn, IncomeView
from app.finance.investments import HOLDING, Deposit, Fund, HoldingIn, Portfolio, Price, PriceCache, Stock, StockIn
from app.finance.parents import Entry, EntryIn, OnHand, OnHandIn, ParentsView
from app.finance.prices import PricesUnavailable
from app.finance.store import FinanceStore, get_finance_store
from app.platform import config
from app.platform.auth import require_access
from app.platform.schemas import Domain, Provenance, StrictModel

logger = logging.getLogger("selfmax")

RECORD_ID = r"^[0-9a-f]{32}$"

router = APIRouter(prefix="/v1/finance", dependencies=[Depends(require_access)])


def _now() -> datetime:
    return datetime.now(config.LOCAL_TZ)


def _record(**fields) -> dict:
    return {
        "domain": Domain.FINANCE,
        "owner": config.OWNER,
        "schema_version": investments.SCHEMA_VERSION,
        "provenance": Provenance.USER_ENTERED,
        "created_at": datetime.now(UTC),
        **fields,
    }


@router.get("/summary", response_model=FinanceSummary)
async def finance_summary() -> FinanceSummary:
    try:
        return await client.fetch_summary()
    except FinanceUnavailable as exc:
        logger.warning("Finance unavailable: %s", exc)
        raise HTTPException(status_code=503, detail="Finance is unavailable.")


# --- Income and savings ---


@router.get("/income")
def get_income(store: FinanceStore = Depends(get_finance_store)) -> IncomeView:
    return plan.view(store.income())


@router.put("/income")
def put_income(body: IncomeIn, store: FinanceStore = Depends(get_finance_store)) -> IncomeView:
    sources = [s.model_copy(update={"name": s.name.strip()}) for s in body.sources]
    income = Income(**_record(id="current", schema_version=plan.SCHEMA_VERSION, sources=sources))
    store.put_income(income)
    return plan.view(income)


# --- Credit card ---


@router.get("/cards")
def get_cards(store: FinanceStore = Depends(get_finance_store)) -> list[CardView]:
    return [cards.view(c, _now().date()) for c in sorted(store.cards(), key=lambda c: c.key)]


@router.put("/cards/{key}")
def put_card(key: CardKey, body: CardIn, store: FinanceStore = Depends(get_finance_store)) -> CardView:
    emis = [e.model_copy(update={"name": e.name.strip()}) for e in body.emis]
    fields = {**body.model_dump(), "name": body.name.strip(), "emis": emis}
    card = Card(**_record(id="current" if key == "idfc" else key, key=key, schema_version=cards.SCHEMA_VERSION, **fields))
    store.put_card(card)
    return cards.view(card, _now().date())


# --- Money held for parents ---


@router.get("/parents")
def get_parents(store: FinanceStore = Depends(get_finance_store)) -> ParentsView:
    return parents.view(store.parents_entries(), store.parents_on_hand())


@router.put("/parents/on-hand")
def put_parents_on_hand(body: OnHandIn, store: FinanceStore = Depends(get_finance_store)) -> ParentsView:
    on_hand = OnHand(**_record(id="current", schema_version=parents.SCHEMA_VERSION, as_of=_now().date(), **body.model_dump()))
    store.put_parents_on_hand(on_hand)
    return parents.view(store.parents_entries(), on_hand)


@router.post("/parents/entries", status_code=201)
def add_parents_entry(body: EntryIn, store: FinanceStore = Depends(get_finance_store)) -> ParentsView:
    if body.happened_on > _now().date():
        raise HTTPException(status_code=422, detail="That date is in the future.")
    entries = store.parents_entries()
    if reason := parents.problem(entries, body):
        raise HTTPException(status_code=422, detail=reason)
    entry = Entry(**_record(id=uuid.uuid4().hex, schema_version=parents.SCHEMA_VERSION, **{**body.model_dump(), "note": body.note.strip()}))
    store.put_parents_entry(entry)
    return parents.view([*entries, entry], store.parents_on_hand())


@router.delete("/parents/entries/{entry_id}", status_code=204)
def delete_parents_entry(entry_id: str = Path(pattern=RECORD_ID), store: FinanceStore = Depends(get_finance_store)) -> None:
    if not store.delete_parents_entry(entry_id):
        raise HTTPException(status_code=404, detail="Entry not found.")


# --- Investments ---


class Instrument(StrictModel):
    code: str  # NSE symbol or AMFI scheme code
    name: str
    price: float
    as_of: date


def _current_prices(store: FinanceStore, holdings: list, now: datetime) -> dict[str, Price]:
    """The last saved prices, updated from the official files where they can be downloaded."""
    saved = store.prices()
    known = dict(saved.prices) if saved else {}
    wanted = {key for holding in holdings if (key := investments.market_key(holding))}
    if saved and now - saved.updated_at < prices.KEPT_FOR and wanted <= known.keys():
        return known  # checked recently: a new instance need not download the official files again
    fresh = dict(known)
    loaded = False
    for prefix, load in (("nse", prices.stocks), ("amfi", prices.funds)):
        keys = {key for key in wanted if key.startswith(f"{prefix}:")}
        if not keys:
            continue
        try:
            quotes = load(now)
        except PricesUnavailable:
            continue  # keep showing the last saved prices, with their dates
        loaded = True
        for key in keys:
            quote = quotes.get(key.split(":", 1)[1])
            if quote:
                fresh[key] = Price(price=quote.price, as_of=quote.as_of, source=quote.source)
    if fresh != known or loaded:
        store.put_prices(PriceCache(updated_at=now, prices=fresh))
    return fresh


@router.get("/portfolio")
def get_portfolio(store: FinanceStore = Depends(get_finance_store)) -> Portfolio:
    now = _now()
    holdings = store.holdings()
    return investments.portfolio(holdings, _current_prices(store, holdings, now), now.date())


def _check_listed(body) -> None:
    """Reject an unknown NSE symbol or AMFI scheme code, when the official file can be checked."""
    try:
        if isinstance(body, StockIn):
            listed, what = body.symbol in prices.stocks(_now()), "an NSE symbol"
        elif body.kind == investments.Kind.FUND:
            listed, what = body.scheme_code in prices.funds(_now()), "an AMFI scheme code"
        else:
            return
    except PricesUnavailable:
        return  # cannot check now; a manual price still works
    if not listed:
        raise HTTPException(status_code=422, detail=f"That is not {what} with a recent price.")


def _holding_or_404(store: FinanceStore, holding_id: str) -> Stock | Fund | Deposit:
    holding = next((h for h in store.holdings() if h.id == holding_id), None)
    if holding is None:
        raise HTTPException(status_code=404, detail="Holding not found.")
    return holding


@router.post("/holdings", status_code=201)
def create_holding(body: HoldingIn, store: FinanceStore = Depends(get_finance_store)) -> Stock | Fund | Deposit:
    _check_listed(body)
    holding = HOLDING.validate_python({**_record(id=uuid.uuid4().hex), **body.model_dump()})
    store.put_holding(holding)
    return holding


@router.put("/holdings/{holding_id}")
def replace_holding(
    body: HoldingIn, holding_id: str = Path(pattern=RECORD_ID), store: FinanceStore = Depends(get_finance_store)
) -> Stock | Fund | Deposit:
    old = _holding_or_404(store, holding_id)
    _check_listed(body)
    holding = HOLDING.validate_python({**_record(id=old.id, created_at=old.created_at), **body.model_dump()})
    store.put_holding(holding)
    return holding


@router.delete("/holdings/{holding_id}", status_code=204)
def delete_holding(holding_id: str = Path(pattern=RECORD_ID), store: FinanceStore = Depends(get_finance_store)) -> None:
    if not store.delete_holding(holding_id):
        raise HTTPException(status_code=404, detail="Holding not found.")


def _search(load, search, q: str) -> list[Instrument]:
    try:
        quotes = load(_now())
    except PricesUnavailable:
        raise HTTPException(status_code=503, detail="The official price list is unavailable right now.")
    return [Instrument(code=code, name=quote.name, price=quote.price, as_of=quote.as_of) for code, quote in search(quotes, q)]


@router.get("/stocks")
def search_stocks(q: str = Query(min_length=1, max_length=40)) -> list[Instrument]:
    """NSE stocks and ETFs by symbol or name."""
    return _search(prices.stocks, prices.search_stocks, q)


@router.get("/funds")
def search_funds(q: str = Query(min_length=2, max_length=60)) -> list[Instrument]:
    """Mutual fund schemes by name; each plan and option has its own scheme code."""
    return _search(prices.funds, prices.search_funds, q)
