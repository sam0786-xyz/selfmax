import pytest
from fastapi import HTTPException

from app.finance import imports
from tests.conftest import AUTH
from tests.test_finance_investments import FUND, STOCK, add, store  # noqa: F401

BASE = "/v1/finance"


def test_cash_and_direct_repayments_are_distinct(client, store):  # noqa: F811
    def record(kind, amount, person="Father"):
        return client.post(BASE + "/parents/entries", headers=AUTH, json={
            "person": person, "kind": kind, "amount": amount, "happened_on": "2026-12-01",
        })

    assert record("received", 20000).json()["on_hand"] == 20000
    assert client.put(BASE + "/parents/on-hand", headers=AUTH, json={"amount": 15000}).is_success
    view = record("gave_back", 5000).json()
    assert (view["held"], view["on_hand"], view["owed"]) == (15000, 10000, 5000)
    assert record("gave_back", 1000, "Mother").status_code == 422
    assert record("direct", 2000).json()["owed"] == 3000
    assert record("restore", 3000).json()["owed"] == 0
    assert record("draw", 2000).json()["owed"] == 2000
    assert record("received", 3000, "Mother").json()["balances"] == {"Parents": 0, "Mother": 3000, "Father": 13000}
    assert record("household", 2000, "Mother").json()["owed"] == 2000


def test_sold_stock_and_closed_position(client, store):  # noqa: F811
    key = add(client, STOCK).json()["id"]
    assert add(client, STOCK).status_code == 409
    url = f"{BASE}/holdings/{key}/trades"
    sale = {"side": "sell", "quantity": 2, "price": 110, "fees": 2, "day": "2026-12-02", "revision": 0}
    result = client.post(url, headers=AUTH, json=sale).json()
    assert result["quantity"] == 2 and result["trades"][0]["realised"] == 58
    assert client.post(url, headers=AUTH, json=sale).status_code == 422
    sale["revision"] = 1
    assert client.post(url, headers=AUTH, json={**sale, "quantity": 3}).status_code == 422
    assert client.post(url, headers=AUTH, json=sale).is_success
    result = client.get(BASE + "/portfolio", headers=AUTH).json()
    assert result["realised"] == 116 and result["holdings"] == [] and result["value"] == 0
    assert result["closed"][0]["trades"][1]["proceeds"] == 218
    assert client.delete(f"{BASE}/holdings/{key}", headers=AUTH).status_code == 409
    buy = {**sale, "revision": 2, "side": "buy"}
    assert client.post(url, headers=AUTH, json=buy).json()["avg_price"] == 111


def test_fund_snapshot_and_partial_redemption(client, store):  # noqa: F811
    key = add(client, FUND).json()["id"]
    url = f"{BASE}/holdings/{key}/trades"
    body = {"side": "snapshot", "quantity": 25.5, "price": 2550, "day": "2026-12-01", "revision": 0}
    assert client.post(url, headers=AUTH, json=body).json()["invested"] == 2550
    assert client.post(url, headers=AUTH, json={**body, "revision": 1}).status_code == 422
    result = client.post(url, headers=AUTH, json={**body, "side": "sell", "quantity": 5.5, "price": 120, "revision": 1}).json()
    assert (result["units"], result["invested"], result["trades"][-1]["realised"]) == (20, 2000, 110)


def test_screenshot_is_authenticated_and_preview_only(client, store, monkeypatch):  # noqa: F811
    url = BASE + "/portfolio/preview"
    add(client, STOCK)
    body = {"kind": "stock", "data": "invalid!"}
    assert client.post(url, json=body).status_code == 401
    assert client.post(url, headers=AUTH, json=body).status_code == 422
    monkeypatch.setattr(imports, "read_image", lambda _: "Stock Qty Avg Price LTP\nALPHA 3 80 112.50\nBETA 12 10 14")
    rows = client.post(url, headers=AUTH, json=body).json()
    assert rows[0] == {"name": "ALPHA", "quantity": 3, "cost": 80}
    assert len(store.holdings()) == 1 and store.holdings()[0].quantity == 4
    assert imports.screenshot_rows("Example Fund\nUnits 5.25 Invested 1,230.50", "fund") == [
        {"name": "Example Fund", "quantity": 5.25, "cost": 1230.50}
    ]
    assert imports.screenshot_rows("Example Fund\nUnits 5.25 Avg 10", "fund")[0]["cost"] == 52.5
    assert "cost" not in imports.screenshot_rows("ALPHA Qty 10 LTP 125", "stock")[0]
    csv = "Trade Date,Stock Code,Action,Quantity,Price\n02-Dec-2026,ALPHA,Sell,3,102.50"
    assert imports.trade_rows(csv) == [{"name": "ALPHA", "quantity": 3, "side": "sell", "cost": 102.50, "day": "2026-12-02"}]


def test_trade_actions_are_read_or_refused_never_skipped():
    def rows(*lines):
        return imports.trade_rows("\n".join(["Trade Date,Stock,Action,Qty,Price", *lines]))

    short = rows("01-Dec-2026,ALPHA,B,1,10", "02-Dec-2026,ALPHA,S,1,11", "02-Dec-2026,ALPHA,BUY,1,12")
    assert [r["side"] for r in short] == ["buy", "sell", "buy"]
    assert len(rows("01-Dec-2026,ALPHA,Buy,1,10", ",,,,", ",Total,,1,10")) == 1
    for action in ("Bonus", ""):
        with pytest.raises(HTTPException, match="Row 3") as refused:
            rows("01-Dec-2026,ALPHA,Buy,1,10", f"01-Dec-2026,ALPHA,{action},1,10")
        assert refused.value.status_code == 422


def test_undo_trade_restores_fund_and_gain(client, store):  # noqa: F811
    key = add(client, {**FUND, "units": 50}).json()["id"]
    url = f"{BASE}/holdings/{key}/trades"
    change = {"side": "sell", "quantity": 25, "price": 30, "revision": 0, "day": "2026-12-01"}
    assert client.post(url, headers=AUTH, json=change).is_success
    assert client.delete(url + "/latest?revision=2", headers=AUTH).status_code == 409
    result = client.delete(url + "/latest?revision=1", headers=AUTH).json()
    assert (result["units"], result["invested"], result["trades"]) == (50, 1000, [])
    assert client.get(BASE + "/portfolio", headers=AUTH).json()["realised"] == 0
