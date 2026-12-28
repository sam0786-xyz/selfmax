"""Money held for parents: totals, checks, routes, and the reminder to put money back. All values are made up."""

from datetime import UTC, date, datetime

import pytest

from app.finance import parents
from app.finance.parents import Entry, EntryIn, Kind, OnHand
from app.finance.recommendations import owed_to_parents
from app.platform.recommendations import recommendation_id
from tests.conftest import AUTH
from tests.test_finance_investments import store  # noqa: F401  (fixture)

NOW = datetime(2026, 12, 10, 9, tzinfo=UTC)
BASE = {"domain": "finance", "owner": "me", "schema_version": 1, "provenance": "user_entered", "created_at": NOW}


def entry(kind, amount, day, n=0):
    return Entry(**BASE, id=f"{n:032x}", kind=kind, amount=amount, happened_on=date(2026, 12, day))


def on_hand(amount, day=8):
    return OnHand(**BASE, id="current", amount=amount, as_of=date(2026, 12, day))


def entries():
    return [
        entry(Kind.RECEIVED, 20000, 1, 1),
        entry(Kind.HOUSEHOLD, 1500, 2, 2),
        entry(Kind.GAVE_BACK, 1000, 9, 3),
    ]


def test_theirs_less_what_you_have_is_owed():
    view = parents.view(entries(), on_hand(16000))
    assert (view.held, view.on_hand, view.owed) == (17500, 16000, 1500)
    assert view.on_hand_on == date(2026, 12, 8)
    assert [e.happened_on.day for e in view.entries] == [9, 2, 1]


def test_nothing_owed_when_you_have_it_all_or_more():
    assert parents.view(entries(), on_hand(17500)).owed == 0
    assert parents.view(entries(), on_hand(18000)).owed == 0


def test_owed_unknown_until_on_hand_is_entered():
    view = parents.view(entries(), None)
    assert (view.held, view.on_hand, view.owed) == (17500, None, None)


def test_older_used_and_repaid_entries_are_listed_not_counted():
    old = [*entries(), entry(Kind.USED, 4000, 3, 4), entry(Kind.REPAID, 2500, 5, 5)]
    view = parents.view(old, on_hand(16000))
    assert (view.held, view.owed) == (17500, 1500)
    assert len(view.entries) == 5


@pytest.mark.parametrize(
    "kind, amount, ok",
    [
        (Kind.HOUSEHOLD, 17500, True),
        (Kind.HOUSEHOLD, 17501, False),  # more than is theirs
        (Kind.GAVE_BACK, 17501, False),
        (Kind.RECEIVED, 10_000_000, True),
        (Kind.USED, 10, False),  # replaced by the amount on hand
        (Kind.REPAID, 10, False),
    ],
)
def test_problem(kind, amount, ok):
    new = EntryIn(kind=kind, amount=amount, happened_on=date(2026, 12, 10))
    assert (parents.problem(entries(), new) is None) == ok


def test_reminder_while_money_is_owed():
    (reminder,) = owed_to_parents(entries(), on_hand(16000), date(2026, 12, 10), NOW)
    assert reminder.title == "Put back ₹1,500 of your parents' money"
    assert "8 Dec" in reminder.summary
    assert reminder.priority == "normal"
    assert reminder.id == recommendation_id("finance.parents_owed:2026-w50")  # one a week


def test_reminder_is_high_priority_30_days_after_on_hand_was_entered():
    (reminder,) = owed_to_parents(entries(), on_hand(16000), date(2027, 1, 8), NOW)
    assert reminder.priority == "high"


def test_no_reminder_when_nothing_is_owed_or_on_hand_is_unknown():
    assert owed_to_parents(entries(), on_hand(17500), date(2026, 12, 10), NOW) == []
    assert owed_to_parents(entries(), None, date(2026, 12, 10), NOW) == []
    assert owed_to_parents([], None, date(2026, 12, 10), NOW) == []


class TestRoutes:
    def test_add_list_and_delete(self, client, store):  # noqa: F811
        assert client.get("/v1/finance/parents", headers=AUTH).json()["held"] == 0

        body = {"kind": "received", "amount": 5000, "happened_on": "2026-12-01", "note": "  Kept for them "}
        response = client.post("/v1/finance/parents/entries", headers=AUTH, json=body)
        assert response.status_code == 201
        assert response.json()["held"] == 5000
        assert response.json()["owed"] == 0
        assert response.json()["on_hand"] == 5000
        (saved,) = response.json()["entries"]
        assert saved["note"] == "Kept for them"

        assert client.delete(f"/v1/finance/parents/entries/{saved['id']}", headers=AUTH).status_code == 204
        assert client.delete(f"/v1/finance/parents/entries/{saved['id']}", headers=AUTH).status_code == 404

    def test_on_hand_sets_what_is_owed(self, client, store):  # noqa: F811
        client.post("/v1/finance/parents/entries", headers=AUTH, json={"kind": "received", "amount": 5000, "happened_on": "2026-12-01"})
        response = client.put("/v1/finance/parents/on-hand", headers=AUTH, json={"amount": 3500})
        assert response.status_code == 200
        assert (response.json()["on_hand"], response.json()["owed"]) == (3500, 1500)
        assert response.json()["on_hand_on"] is not None
        assert client.get("/v1/finance/parents", headers=AUTH).json()["owed"] == 1500

    @pytest.mark.parametrize("body", [{"amount": -1}, {"amount": 10_000_001}, {"amount": "lots"}, {}])
    def test_invalid_on_hand_is_422(self, client, store, body):  # noqa: F811
        assert client.put("/v1/finance/parents/on-hand", headers=AUTH, json=body).status_code == 422

    def test_rejects_more_than_there_is(self, client, store):  # noqa: F811
        body = {"kind": "household", "amount": 100, "happened_on": "2026-12-01"}
        response = client.post("/v1/finance/parents/entries", headers=AUTH, json=body)
        assert response.status_code == 422
        assert "₹0 of the money is your parents'" in response.json()["message"]

    @pytest.mark.parametrize(
        "body",
        [
            {"kind": "received", "amount": 0, "happened_on": "2026-12-01"},
            {"kind": "borrowed", "amount": 10, "happened_on": "2026-12-01"},
            {"kind": "used", "amount": 10, "happened_on": "2026-12-01"},  # no longer recorded
            {"kind": "received", "amount": 10, "happened_on": "2026-12-03"},  # after today (2 Dec in these tests)
            {"kind": "received", "amount": 10, "happened_on": "2026-12-01", "note": "x" * 81},
        ],
    )
    def test_invalid_entries_are_422(self, client, store, body):  # noqa: F811
        assert client.post("/v1/finance/parents/entries", headers=AUTH, json=body).status_code == 422
