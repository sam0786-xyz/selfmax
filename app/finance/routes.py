"""Finance API: the CFO summary, the income plan, credit card settings, money held for parents, and investment holdings."""

import logging
import uuid
from datetime import UTC, date, datetime

from fastapi import APIRouter, Depends, HTTPException, Path, Query
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import RedirectResponse
from pydantic import Field

from app.finance import card as cards
from app.finance import client, imports, investments, parents, prices
from app.finance import income as plan
from app.finance.card import Card, CardIn, CardKey, CardView, Payment, Statement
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


@router.get("/cfo")
def open_cfo():
    if not config.CFO_BASE_URL:
        raise HTTPException(503, "Personal CFO is not configured.")
    return RedirectResponse(config.CFO_BASE_URL.rstrip("/") + "/#feedFilters")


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


@router.get("/plan")
def get_plan(store: FinanceStore = Depends(get_finance_store)) -> plan.Plan:
    return store.plan()


@router.put("/plan")
def save_plan(body: plan.Plan, store: FinanceStore = Depends(get_finance_store)) -> plan.Plan:
    store.put_plan(body)
    return body


# --- Credit card ---


class CardEdit(CardIn):
    revision: int = Field(ge=0)  # the one the browser loaded


class StatementEdit(Statement):
    revision: int = Field(ge=0)


class PaymentAnswer(StrictModel):
    revision: int = Field(ge=0)
    statement_on: date | None  # None: not a payment for any of these bills
    included: bool = False


async def _payments() -> dict[str, list[Payment]] | None:
    """The bill payments the CFO has read, or None if it cannot say."""
    try:
        return (await client.fetch_summary()).card_payments
    except FinanceUnavailable as exc:
        logger.warning("Card payments unavailable: %s", exc)
        return None


@router.get("/cards")
async def get_cards(store: FinanceStore = Depends(get_finance_store)) -> list[CardView]:
    payments = await _payments()
    today = _now().date()
    settled = await run_in_threadpool(cards.settle, store, payments, today)
    return [
        cards.view(c, None if payments is None else payments.get(c.key, []), today) for c in sorted(settled, key=lambda c: c.key)
    ]


def _card(store: FinanceStore, key: CardKey) -> Card | None:
    return next((c for c in store.cards() if c.key == key), None)


def _save_card(store: FinanceStore, card: Card, previous: Card | None, revision: int) -> Card:
    """Save an edit made on ``revision``: a tab opened before a newer save cannot overwrite it."""
    if reason := cards.problem(card):
        raise HTTPException(422, reason)
    card.revision = revision + 1
    if revision != (previous.revision if previous else 0) or not store.replace_card(card, previous):
        raise HTTPException(409, "This card changed. Refresh and try again.")
    return card


@router.put("/cards/{key}")
def put_card(key: CardKey, body: CardEdit, store: FinanceStore = Depends(get_finance_store)) -> Card:
    emis = [e.model_copy(update={"name": e.name.strip()}) for e in body.emis]
    fields = {**body.model_dump(exclude={"revision"}), "name": body.name.strip(), "emis": emis}
    previous = _card(store, key)
    card = Card(**_record(id="current" if key == "idfc" else key, key=key, schema_version=cards.SCHEMA_VERSION, **fields))
    if previous:
        card.created_at = previous.created_at
        card.statements, card.allocations = previous.statements, previous.allocations
    return _save_card(store, card, previous, body.revision)


@router.put("/cards/{key}/statement")
def record_statement(key: CardKey, body: StatementEdit, store: FinanceStore = Depends(get_finance_store)) -> Card:
    card = _card(store, key)
    if not card:
        raise HTTPException(404, "Save card settings first.")
    if body.statement_on > _now().date():
        raise HTTPException(422, "That statement has not been issued yet.")
    statement = Statement(**body.model_dump(exclude={"revision"}))
    others = [s for s in card.statements if s.statement_on != body.statement_on]
    return _save_card(store, card.model_copy(update={"statements": [*others, statement]}), card, body.revision)


@router.put("/cards/{key}/payments/{payment_id}")
async def answer_payment(
    key: CardKey, body: PaymentAnswer, payment_id: str = Path(max_length=64), store: FinanceStore = Depends(get_finance_store)
) -> Card:
    """Say which bill an emailed payment was for, or change an earlier answer."""
    card = await run_in_threadpool(_card, store, key)
    if not card:
        raise HTTPException(404, "Save card settings first.")
    known = card.allocations.get(payment_id)
    if not known:
        known = next((p for p in ((await _payments()) or {}).get(key, []) if p.id == payment_id), None)
    if not known:
        raise HTTPException(404, "Payment not found.")
    if body.statement_on and body.statement_on not in {s.statement_on for s in card.statements}:
        raise HTTPException(422, "Save that bill's amount first.")
    answer = cards.Allocation(
        paid_on=known.paid_on, amount_paise=known.amount_paise, statement_on=body.statement_on,
        included=body.included and body.statement_on is not None,
    )
    updated = card.model_copy(update={"allocations": {**card.allocations, payment_id: answer}})
    return await run_in_threadpool(_save_card, store, updated, card, body.revision)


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
    now = parents.view(entries, store.parents_on_hand())
    if body.kind in (parents.Kind.DIRECT, parents.Kind.RESTORE) and (now.owed is None or body.amount > now.owed):
        raise HTTPException(422, "Check the amount still to put back. Update the cash count if needed.")
    if body.kind == parents.Kind.DRAW and (now.on_hand is None or body.amount > now.held):
        raise HTTPException(422, "Check your family cash balance first.")
    if body.kind in (parents.Kind.HOUSEHOLD, parents.Kind.GAVE_BACK, parents.Kind.DRAW):
        if now.on_hand is not None and body.amount > now.on_hand:
            raise HTTPException(422, "That exceeds the family cash you have. Use Repay directly for your own money.")
    fields = {**body.model_dump(), "note": body.note.strip()}
    entry = Entry(automatic=True, **_record(id=uuid.uuid4().hex, schema_version=parents.SCHEMA_VERSION, **fields))
    store.put_parents_entry(entry)
    return parents.view([*entries, entry], store.parents_on_hand())


@router.delete("/parents/entries/{entry_id}", status_code=204)
def delete_parents_entry(entry_id: str = Path(pattern=RECORD_ID), store: FinanceStore = Depends(get_finance_store)) -> None:
    remaining = [e for e in store.parents_entries() if e.id != entry_id]
    after = parents.view(remaining, store.parents_on_hand())
    if min(after.balances.values()) < 0 or (after.on_hand or 0) < 0:
        raise HTTPException(409, "Undo the later payments first.")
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
    if body.kind != "fd" and any(investments.market_key(h) == investments.market_key(body) for h in store.holdings()):
        raise HTTPException(409, "Already tracked. Update the existing position instead.")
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
    if old.kind != body.kind or investments.market_key(old) != investments.market_key(holding):
        raise HTTPException(422, "Add a separate holding for a different investment.")
    if isinstance(old, Stock | Fund):
        holding.trades = old.trades
        if old.trades:
            before = (old.quantity, old.avg_price) if isinstance(old, Stock) else (old.units, old.invested)
            after = (holding.quantity, holding.avg_price) if isinstance(holding, Stock) else (holding.units, holding.invested)
            if before != after:
                raise HTTPException(409, "Use a trade or a snapshot to change this position.")
    if not store.replace_holding(old, holding):
        raise HTTPException(409, "This holding changed. Refresh and try again.")
    return holding


@router.post("/holdings/{holding_id}/trades")
def record_trade(
    body: investments.TradeIn, holding_id: str = Path(pattern=RECORD_ID), store: FinanceStore = Depends(get_finance_store)
):
    old = _holding_or_404(store, holding_id)
    if not isinstance(old, Stock | Fund):
        raise HTTPException(422, "Choose a stock or mutual fund.")
    try:
        updated = investments.trade(old, body, _now().date())
    except ValueError as exc:
        raise HTTPException(422, str(exc) if type(exc) is ValueError else "Check the resulting quantity and cost.")
    if not store.replace_holding(old, updated):
        raise HTTPException(409, "This holding changed. Refresh and try again.")
    return updated


@router.delete("/holdings/{holding_id}/trades/latest")
def undo_trade(
    revision: int = Query(ge=1), holding_id: str = Path(pattern=RECORD_ID), store: FinanceStore = Depends(get_finance_store)
):
    old = _holding_or_404(store, holding_id)
    if not isinstance(old, Stock | Fund) or len(old.trades) != revision:
        raise HTTPException(409, "Refresh the trade history before undoing.")
    last = old.trades[-1]
    if isinstance(old, Stock):
        values = dict(quantity=last.previous_quantity, avg_price=last.previous_cost)
    else:
        values = dict(units=last.previous_quantity, invested=last.previous_cost)
    updated = type(old).model_validate({**old.model_dump(), **values, "trades": old.trades[:-1]})
    if not store.replace_holding(old, updated):
        raise HTTPException(409, "The position changed. Refresh and try again.")
    return updated


@router.delete("/holdings/{holding_id}", status_code=204)
def delete_holding(holding_id: str = Path(pattern=RECORD_ID), store: FinanceStore = Depends(get_finance_store)) -> None:
    if getattr(_holding_or_404(store, holding_id), "trades", []):
        raise HTTPException(409, "This holding has a history. Use Sell to close it.")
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


@router.post("/portfolio/preview")
def preview_holdings(body: imports.Upload) -> list[dict]:
    if body.kind == "trades":
        rows = imports.trade_rows(body.data)
    else:
        rows = imports.screenshot_rows(imports.read_image(body.data), body.kind)
    if not rows:
        raise HTTPException(422, "Include names, quantities and cost labels in your screenshot, or use the equity Trade Book CSV.")
    return rows
