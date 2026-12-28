"""Income plan, holdings, official prices, and portfolio values. All names, codes and
amounts here are made up; the market files are small synthetic copies of the real formats."""

import io
import zipfile
from datetime import UTC, date, datetime, timedelta

import pytest

from app.finance import client as finance_client
from app.finance import prices, routes
from app.finance.investments import DepositIn, deposit_value
from app.finance.prices import PricesUnavailable, Quote, parse_amfi, parse_bhavcopy, search_funds, search_stocks
from app.finance.store import get_finance_store
from tests.conftest import AUTH

NOW = datetime(2026, 12, 2, 20, 0, tzinfo=UTC)

AMFI = """Scheme Code;ISIN Div Payout/ ISIN Growth;ISIN Div Reinvestment;Scheme Name;Plan;Option;Net Asset Value;Date

Open Ended Schemes(Equity Scheme - Large Cap Fund)

Example Mutual Fund

100001;INF000A01011;-;Example Index Fund;Direct Plan;Growth;150.25;01-Dec-2026
100002;INF000A01029;-;Example Index Fund;Regular Plan;Growth;148.10;01-Dec-2026
100003;-;INF000A01037;Example Index Fund;Direct Plan;IDCW Payout;N.A.;01-Dec-2026
100004;INF000A01045;-;Example Old Fund;;;12.00;14-Jul-2020
"""

BHAV_HEADER = "TradDt,BizDt,Sgmt,Src,FinInstrmTp,FinInstrmId,ISIN,TckrSymb,SctySrs,FinInstrmNm,OpnPric,ClsPric,PrvsClsgPric"


def bhavcopy(rows: list[str]) -> bytes:
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as archive:
        archive.writestr("BhavCopy_NSE_CM_0_0_0_20261202_F_0000.csv", "\n".join([BHAV_HEADER, *rows]) + "\n")
    return buffer.getvalue()


BHAV = bhavcopy(
    [
        "2026-12-02,2026-12-02,CM,NSE,STK,1,INE000A01011,ALPHA,BL,ALPHA INDUSTRIES LTD,101,99.00,100",  # block deal: ignored
        "2026-12-02,2026-12-02,CM,NSE,STK,1,INE000A01011,ALPHA,EQ,ALPHA INDUSTRIES LTD,101,100.50,100",
        "2026-12-02,2026-12-02,CM,NSE,STK,2,INE000A01029,BETAGOLD,EQ,BETA GOLD ETF,50,52.00,51",
        "2026-12-02,2026-12-02,CM,NSE,STK,3,IN0000000001,GSEC30,GS,GOVT SECURITY 2030,99,99.10,99",  # not a stock
    ]
)


# --- Parsing and search ---


def test_parse_amfi_keeps_navs_and_names_plan_and_option():
    funds = parse_amfi(AMFI)
    assert funds["100001"] == Quote(name="Example Index Fund - Direct Plan - Growth", price=150.25, as_of=date(2026, 12, 1), source="amfi")
    assert funds["100002"].price == 148.10
    assert "100003" not in funds  # N.A.
    assert funds["100004"].name == "Example Old Fund"


def test_parse_bhavcopy_prefers_the_normal_series():
    stocks = parse_bhavcopy(BHAV)
    assert stocks["ALPHA"] == Quote(name="ALPHA INDUSTRIES LTD", price=100.50, as_of=date(2026, 12, 2), source="nse")
    assert stocks["BETAGOLD"].price == 52.00
    assert "GSEC30" not in stocks


BSE = (
    BHAV_HEADER + "\n"
    "2026-12-02,2026-12-02,CM,BSE,STK,500001,INE000A01011,ALPHA,A,ALPHA INDUSTRIES LTD.,101,100.40,100\n"
    "2026-12-02,2026-12-02,CM,BSE,STK,500002,INE000A01029,BETAGOLD,E,Beta Gold ETF,50,52.05,51\n"
).encode()


def test_parse_bse_bhavcopy_takes_every_row():
    stocks = parse_bhavcopy(BSE)
    assert stocks["ALPHA"] == Quote(name="ALPHA INDUSTRIES LTD.", price=100.40, as_of=date(2026, 12, 2), source="bse")
    assert stocks["BETAGOLD"].price == 52.05


def test_stocks_fall_back_to_bse_when_nse_refuses(monkeypatch):
    def download(url):
        if "nseindia" in url:
            raise PricesUnavailable("HTTPStatusError 403")
        return BSE if "20261201" in url else None

    monkeypatch.setattr(prices, "download", download)
    monkeypatch.setattr(prices, "_kept", {})
    quote = prices.stocks(NOW)["ALPHA"]
    assert (quote.price, quote.source) == (100.40, "bse")


def test_search_funds_needs_every_word_and_a_recent_nav():
    funds = parse_amfi(AMFI)
    assert [code for code, _ in search_funds(funds, "index direct")] == ["100001"]
    assert [code for code, _ in search_funds(funds, "example")] == ["100001", "100002"]  # the 2020 fund is closed


def test_search_stocks_ranks_symbol_matches_first():
    stocks = parse_bhavcopy(BHAV)
    assert [s for s, _ in search_stocks(stocks, "betagold")] == ["BETAGOLD"]
    assert [s for s, _ in search_stocks(stocks, "gold")] == ["BETAGOLD"]  # by name
    assert [s for s, _ in search_stocks(stocks, "al")] == ["ALPHA"]


def test_stocks_walk_back_to_the_last_trading_day(monkeypatch):
    asked = []

    def download(url):
        asked.append(url)
        return BHAV if "20261130" in url else None

    monkeypatch.setattr(prices, "download", download)
    monkeypatch.setattr(prices, "_kept", {})
    assert prices.stocks(NOW)["ALPHA"].price == 100.50
    assert [u.split("_")[-3] for u in asked] == ["20261202", "20261201", "20261130"]
    prices.stocks(NOW)
    assert len(asked) == 3  # kept in memory


def test_failed_download_is_not_retried_at_once(monkeypatch):
    calls = []

    def download(url):
        calls.append(url)
        raise PricesUnavailable("ConnectTimeout")

    monkeypatch.setattr(prices, "download", download)
    monkeypatch.setattr(prices, "_kept", {})
    for _ in range(2):
        with pytest.raises(PricesUnavailable):
            prices.funds(NOW)
    assert len(calls) == 1


# --- Valuation ---


def test_deposit_compounds_quarterly_until_maturity():
    deposit = DepositIn(kind="fd", name="Bank", principal=10000, rate=8, start_date=date(2025, 12, 2), maturity_date=date(2026, 12, 2))
    assert deposit_value(deposit, date(2025, 12, 2)) == 10000
    assert deposit_value(deposit, date(2026, 12, 2)) == pytest.approx(10824.32)  # 10000 * 1.02^4
    assert deposit_value(deposit, date(2030, 1, 1)) == deposit_value(deposit, date(2026, 12, 2))
    paid_out = deposit.model_copy(update={"interest_paid_out": True})
    assert deposit_value(paid_out, date(2026, 12, 2)) == 10000


def test_deposit_must_mature_after_it_starts():
    with pytest.raises(ValueError):
        DepositIn(kind="fd", name="Bank", principal=1, rate=7, start_date=date(2026, 1, 1), maturity_date=date(2026, 1, 1))


# --- Routes ---


class MemoryFinance:
    def __init__(self):
        self.income_doc, self.holding_docs, self.price_doc, self.card_doc = None, {}, None, None
        self.parents_docs, self.on_hand_doc = {}, None

    def income(self):
        return self.income_doc

    def put_income(self, income):
        self.income_doc = income

    def holdings(self):
        return list(self.holding_docs.values())

    def put_holding(self, holding):
        self.holding_docs[holding.id] = holding

    def replace_holding(self, old, updated):
        if self.holding_docs.get(old.id) != old:
            return False
        self.put_holding(updated)
        return True

    def delete_holding(self, holding_id):
        return self.holding_docs.pop(holding_id, None) is not None

    def cards(self):
        return list((self.card_doc or {}).values())

    def replace_card(self, card, previous):
        if (self.card_doc or {}).get(card.key) != previous:
            return False
        self.card_doc = {**(self.card_doc or {}), card.key: card.model_copy(deep=True)}
        return True

    def parents_entries(self):
        return list(self.parents_docs.values())

    def put_parents_entry(self, entry):
        self.parents_docs[entry.id] = entry

    def delete_parents_entry(self, entry_id):
        return self.parents_docs.pop(entry_id, None) is not None

    def parents_on_hand(self):
        return self.on_hand_doc

    def put_parents_on_hand(self, on_hand):
        self.on_hand_doc = on_hand

    def prices(self):
        return self.price_doc

    def put_prices(self, cache):
        self.price_doc = cache


async def no_cfo():
    raise finance_client.FinanceUnavailable("test")


@pytest.fixture
def store(client, monkeypatch):
    memory = MemoryFinance()
    monkeypatch.setattr(routes, "_now", lambda: NOW)
    monkeypatch.setattr(prices, "_kept", {})
    monkeypatch.setattr(prices, "download", lambda url: AMFI.encode() if url == prices.AMFI_URL else BHAV)
    monkeypatch.setattr(finance_client, "fetch_summary", no_cfo)
    client.app.dependency_overrides[get_finance_store] = lambda: memory
    yield memory
    client.app.dependency_overrides.clear()


def offline(monkeypatch):
    def download(url):
        raise PricesUnavailable("ConnectTimeout")

    monkeypatch.setattr(prices, "download", download)
    monkeypatch.setattr(prices, "_kept", {})


STOCK = {"kind": "stock", "symbol": "ALPHA", "name": "Alpha Industries", "quantity": 4, "avg_price": 80}
FUND = {"kind": "fund", "scheme_code": "100001", "name": "Example Index Fund - Direct Plan - Growth", "invested": 1000}
DEPOSIT = {"kind": "fd", "name": "Bank", "principal": 10000, "rate": 8, "start_date": "2025-12-02", "maturity_date": "2026-12-02"}


def add(client, body):
    return client.post("/v1/finance/holdings", headers=AUTH, json=body)


class TestIncome:
    def test_empty_then_saved(self, client, store):
        assert client.get("/v1/finance/income", headers=AUTH).json() == {"sources": [], "total": 0}
        body = {"sources": [{"name": " Salary ", "amount": 1000}, {"name": "Family", "amount": 500}]}
        response = client.put("/v1/finance/income", headers=AUTH, json=body)
        assert response.json() == {"sources": [{"name": "Salary", "amount": 1000}, {"name": "Family", "amount": 500}], "total": 1500}
        assert client.get("/v1/finance/income", headers=AUTH).json()["total"] == 1500

    def test_rejects_bad_amounts(self, client, store):
        response = client.put("/v1/finance/income", headers=AUTH, json={"sources": [{"name": "Salary", "amount": -1}]})
        assert response.status_code == 422


class TestHoldings:
    def test_portfolio_values_each_kind(self, client, store):
        assert add(client, STOCK).status_code == 201
        assert add(client, {**FUND, "units": 10}).status_code == 201
        assert add(client, DEPOSIT).status_code == 201

        result = client.get("/v1/finance/portfolio", headers=AUTH).json()
        stock, fund, deposit = result["holdings"]
        assert (stock["invested"], stock["value"], stock["gain"], stock["gain_pct"]) == (320, 402, 82, 25.62)
        assert stock["price"] == {"price": 100.5, "as_of": "2026-12-02", "source": "nse"}
        assert (fund["value"], fund["gain"]) == (1502.5, 502.5)
        assert fund["price"]["source"] == "amfi"
        assert deposit["estimated"] and deposit["value"] == deposit["maturity_value"] == pytest.approx(10824.32)
        assert result["invested"] == 11320 and result["unvalued"] == 0
        assert [a["kind"] for a in result["allocation"]] == ["stock", "fund", "fd"]
        assert sum(a["share"] for a in result["allocation"]) == pytest.approx(1, abs=0.002)
        assert set(store.price_doc.prices) == {"nse:ALPHA", "amfi:100001"}

    def test_fund_without_units_counts_at_cost(self, client, store):
        add(client, FUND)
        result = client.get("/v1/finance/portfolio", headers=AUTH).json()
        assert result["holdings"][0]["value"] is None and result["holdings"][0]["price"]["price"] == 150.25
        assert (result["value"], result["unvalued"]) == (1000, 1)

    def test_saved_prices_are_used_when_offline(self, client, store, monkeypatch):
        add(client, STOCK)
        client.get("/v1/finance/portfolio", headers=AUTH)
        offline(monkeypatch)
        stock = client.get("/v1/finance/portfolio", headers=AUTH).json()["holdings"][0]
        assert stock["price"] == {"price": 100.5, "as_of": "2026-12-02", "source": "nse"}

    def test_recently_saved_prices_skip_the_download(self, client, store, monkeypatch):
        add(client, STOCK)
        client.get("/v1/finance/portfolio", headers=AUTH)
        calls = []
        monkeypatch.setattr(prices, "_kept", {})  # a new instance
        monkeypatch.setattr(prices, "download", lambda url: calls.append(url) or BHAV)
        assert client.get("/v1/finance/portfolio", headers=AUTH).json()["holdings"][0]["price"]["price"] == 100.5
        assert calls == []
        monkeypatch.setattr(routes, "_now", lambda: NOW + timedelta(hours=2))
        client.get("/v1/finance/portfolio", headers=AUTH)
        assert calls  # an hour later it checks again

    def test_newer_manual_price_wins(self, client, store):
        add(client, {**STOCK, "manual_price": 90, "manual_price_on": "2026-12-01"})
        add(client, {**STOCK, "symbol": "BETAGOLD", "name": "Beta Gold ETF", "manual_price": 60, "manual_price_on": "2026-12-02"})
        alpha, beta = client.get("/v1/finance/portfolio", headers=AUTH).json()["holdings"]
        assert alpha["price"]["source"] == "nse"  # official is newer
        assert beta["price"] == {"price": 60, "as_of": "2026-12-02", "source": "manual"}  # same day: the user's wins

    def test_manual_price_needs_its_date(self, client, store):
        assert add(client, {**STOCK, "manual_price": 90}).status_code == 422

    def test_unknown_symbol_or_scheme_is_rejected(self, client, store):
        assert add(client, {**STOCK, "symbol": "NOPE"}).json()["message"] == "That is not an NSE symbol with a recent price."
        assert add(client, {**FUND, "scheme_code": "100004"}).status_code == 201  # listed, even if old
        assert add(client, {**FUND, "scheme_code": "999999"}).status_code == 422

    def test_unknown_symbol_is_accepted_when_the_list_is_unavailable(self, client, store, monkeypatch):
        offline(monkeypatch)
        assert add(client, {**STOCK, "symbol": "NEWLIST", "manual_price": 10, "manual_price_on": "2026-12-02"}).status_code == 201
        stock = client.get("/v1/finance/portfolio", headers=AUTH).json()["holdings"][0]
        assert stock["price"]["source"] == "manual"

    def test_replace_and_delete(self, client, store):
        created = add(client, STOCK).json()
        response = client.put(f"/v1/finance/holdings/{created['id']}", headers=AUTH, json={**STOCK, "quantity": 6})
        assert response.json()["quantity"] == 6 and response.json()["created_at"] == created["created_at"]
        assert client.delete(f"/v1/finance/holdings/{created['id']}", headers=AUTH).status_code == 204
        assert client.delete(f"/v1/finance/holdings/{created['id']}", headers=AUTH).status_code == 404
        assert client.put(f"/v1/finance/holdings/{'0' * 32}", headers=AUTH, json=STOCK).status_code == 404

    def test_empty_portfolio(self, client, store):
        result = client.get("/v1/finance/portfolio", headers=AUTH).json()
        assert (result["holdings"], result["value"], result["gain_pct"], result["allocation"]) == ([], 0, None, [])


class TestSearch:
    def test_funds(self, client, store):
        (fund,) = client.get("/v1/finance/funds", headers=AUTH, params={"q": "index direct"}).json()
        assert fund == {"code": "100001", "name": "Example Index Fund - Direct Plan - Growth", "price": 150.25, "as_of": "2026-12-01"}

    def test_stocks(self, client, store):
        assert [s["code"] for s in client.get("/v1/finance/stocks", headers=AUTH, params={"q": "gold"}).json()] == ["BETAGOLD"]

    def test_unavailable(self, client, store, monkeypatch):
        offline(monkeypatch)
        assert client.get("/v1/finance/stocks", headers=AUTH, params={"q": "gold"}).status_code == 503

