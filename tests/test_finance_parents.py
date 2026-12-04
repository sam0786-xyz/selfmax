"""Money held for parents: totals, checks, routes, and the reminder to put money back. All values are made up."""

from datetime import UTC, date, datetime

import pytest

from app.finance import parents
from app.finance.parents import Entry, EntryIn, Kind
from app.finance.recommendations import owed_to_parents
from app.platform.recommendations import recommendation_id
from tests.conftest import AUTH
from tests.test_finance_investments import store  # noqa: F401  (fixture)

NOW = datetime(2026, 12, 10, 9, tzinfo=UTC)
BASE = {"domain": "finance", "owner": "me", "schema_version": 1, "provenance": "user_entered", "created_at": NOW}


def entry(kind, amount, day, n=0):
    return Entry(**BASE, id=f"{n:032x}", kind=kind, amount=amount, happened_on=date(2026, 12, day))


def entries():
    return [
        entry(Kind.RECEIVED, 20000, 1, 1),
        entry(Kind.HOUSEHOLD, 1500, 2, 2),
        entry(Kind.USED, 4000, 3, 3),
        entry(Kind.USED, 2000, 5, 4),
        entry(Kind.REPAID, 4500, 8, 5),
        entry(Kind.GAVE_BACK, 1000, 9, 6),
    ]


def test_totals():
    view = parents.view(entries())
    assert (view.held, view.owed, view.with_you) == (17500, 1500, 16000)
    assert [e.happened_on.day for e in view.entries] == [9, 8, 5, 3, 2, 1]


def test_repayments_clear_the_oldest_loan_first():
    assert parents.view(entries()).owed_since == date(2026, 12, 5)  # 4,500 clears the 4,000 loan, half of the 2,000
    assert parents.view(entries()[:4]).owed_since == date(2026, 12, 3)
    assert parents.view([*entries(), entry(Kind.REPAID, 1500, 9, 7)]).owed_since is None


@pytest.mark.parametrize(
    "kind, amount, ok",
    [
        (Kind.REPAID, 1500, True),
        (Kind.REPAID, 1501, False),  # more than is owed
        (Kind.HOUSEHOLD, 16000, True),
        (Kind.HOUSEHOLD, 16001, False),  # more than is on hand
        (Kind.USED, 16001, False),
        (Kind.GAVE_BACK, 16001, False),
        (Kind.RECEIVED, 10_000_000, True),
    ],
)
def test_problem(kind, amount, ok):
    new = EntryIn(kind=kind, amount=amount, happened_on=date(2026, 12, 10))
    assert (parents.problem(entries(), new) is None) == ok


def test_reminder_while_money_is_owed():
    (reminder,) = owed_to_parents(entries(), date(2026, 12, 10), NOW)
    assert reminder.title == "Put back ₹1,500 of your parents' money"
    assert "5 Dec" in reminder.summary
    assert reminder.priority == "normal"
    assert reminder.id == recommendation_id("finance.parents_owed:2026-w50")  # one a week


def test_reminder_is_high_priority_after_30_days():
    (reminder,) = owed_to_parents(entries(), date(2027, 1, 6), NOW)
    assert reminder.priority == "high"


def test_no_reminder_when_nothing_is_owed():
    assert owed_to_parents(entries()[:2], date(2026, 12, 10), NOW) == []
    assert owed_to_parents([], date(2026, 12, 10), NOW) == []


class TestRoutes:
    def test_add_list_and_delete(self, client, store):  # noqa: F811
        assert client.get("/v1/finance/parents", headers=AUTH).json()["held"] == 0

        body = {"kind": "received", "amount": 5000, "happened_on": "2026-12-01", "note": "  Kept for them "}
        response = client.post("/v1/finance/parents/entries", headers=AUTH, json=body)
        assert response.status_code == 201
        assert response.json()["held"] == 5000
        (saved,) = response.json()["entries"]
        assert saved["note"] == "Kept for them"

        used = client.post("/v1/finance/parents/entries", headers=AUTH, json={"kind": "used", "amount": 1000, "happened_on": "2026-12-02"})
        assert used.json()["owed"] == 1000 and used.json()["with_you"] == 4000

        assert client.delete(f"/v1/finance/parents/entries/{saved['id']}", headers=AUTH).status_code == 204
        assert client.delete(f"/v1/finance/parents/entries/{saved['id']}", headers=AUTH).status_code == 404

    def test_rejects_more_than_there_is(self, client, store):  # noqa: F811
        body = {"kind": "household", "amount": 100, "happened_on": "2026-12-01"}
        response = client.post("/v1/finance/parents/entries", headers=AUTH, json=body)
        assert response.status_code == 422
        assert "₹0 of your parents' money on hand" in response.json()["message"]

    @pytest.mark.parametrize(
        "body",
        [
            {"kind": "received", "amount": 0, "happened_on": "2026-12-01"},
            {"kind": "borrowed", "amount": 10, "happened_on": "2026-12-01"},
            {"kind": "received", "amount": 10, "happened_on": "2026-12-03"},  # after today (2 Dec in these tests)
            {"kind": "received", "amount": 10, "happened_on": "2026-12-01", "note": "x" * 81},
        ],
    )
    def test_invalid_entries_are_422(self, client, store, body):  # noqa: F811
        assert client.post("/v1/finance/parents/entries", headers=AUTH, json=body).status_code == 422
