"""Credit card settings, statement and due dates, and the card rules. All values are made up."""

from datetime import UTC, date, datetime

import pytest

from app.finance.card import Card, CardIn, due_date, last_statement
from app.finance.client import FinanceSummary
from app.finance.recommendations import propose
from tests.conftest import AUTH
from tests.test_finance_investments import store  # noqa: F401  (fixture)

NOW = datetime(2026, 12, 10, 9, tzinfo=UTC)
BASE = {"id": "current", "domain": "finance", "owner": "me", "schema_version": 1, "provenance": "user_entered", "created_at": NOW}


def card(**changes) -> Card:
    return Card(**{**BASE, "name": "Example Card", "limit": 10000, "statement_day": 22, "due_day": 10, **changes})


def summary(available=9500, tracking_since="2026-11-01T10:00:00+05:30", **changes):
    alerts = {
        "available_limit": available, "available_limit_at": "2026-12-09T20:00:00+05:30",
        "spent_this_month": 500, "tracking_since": tracking_since,
    }
    base = {
        "schema_version": 1, "current_balance": 6000, "days_left": 21, "month": "2026-12", "spending_by_category": {},
        "spending_complete": True, "pending_review_count": 0, "data_updated_at": None, "card": alerts,
    }
    return FinanceSummary.model_validate({**base, **changes})


def titles(today, card_=None, summary_=None):
    return [r.title for r in propose(summary_ or summary(), today, NOW, card=card_ or card())]


@pytest.mark.parametrize(
    "statement_day,due_day,today,statement,due",
    [
        (22, 10, date(2026, 12, 2), date(2026, 11, 22), date(2026, 12, 10)),  # due day falls in the next month
        (22, 10, date(2026, 12, 22), date(2026, 12, 22), date(2027, 1, 10)),
        (5, 25, date(2026, 12, 10), date(2026, 12, 5), date(2026, 12, 25)),  # due in the same month
        (31, 18, date(2027, 2, 28), date(2027, 2, 28), date(2027, 3, 18)),  # day 31 in February
    ],
)
def test_statement_and_due_dates(statement_day, due_day, today, statement, due):
    settings = CardIn(name="Card", limit=1, statement_day=statement_day, due_day=due_day)
    assert last_statement(settings, today) == statement
    assert due_date(settings, statement) == due


def test_bill_reminder_window():
    assert titles(date(2026, 12, 4)) == []  # 6 days before the 10 Dec due date
    assert titles(date(2026, 12, 5)) == ["Pay your Example Card bill in full by 10 Dec"]
    (bill,) = propose(summary(), date(2026, 12, 8), NOW, card=card())
    assert bill.priority == "high" and "about ₹500" in bill.summary
    assert titles(date(2026, 12, 11)) == []  # past due: the next statement has not come yet


def test_no_bill_reminder_without_a_due_day_or_before_tracking():
    assert titles(date(2026, 12, 8), card_=card(due_day=None)) == []
    assert titles(date(2026, 12, 8), summary_=summary(tracking_since="2026-11-25T10:00:00+05:30")) == []  # 22 Nov statement predates it


def test_card_usage_over_30_percent():
    assert titles(date(2026, 12, 1), summary_=summary(available=7000)) == []  # exactly 30%
    (use,) = propose(summary(available=6500), date(2026, 12, 1), NOW, card=card())
    assert use.title == "Card balance is ₹3,500, 35% of your limit"
    assert "under 30% (₹3,000)" in use.summary


def test_no_card_rules_without_settings_or_alerts():
    assert propose(summary(available=1000), date(2026, 12, 8), NOW) == []
    no_alerts = summary().model_copy(update={"card": None})
    assert propose(no_alerts, date(2026, 12, 8), NOW, card=card()) == []


def test_summary_without_card_field_is_accepted():
    data = summary().model_dump(mode="json")
    del data["card"]
    assert FinanceSummary.model_validate(data).card is None


class TestRoutes:
    def test_empty_then_saved(self, client, store):  # noqa: F811
        assert client.get("/v1/finance/card", headers=AUTH).json() is None
        body = {"name": " Example Card ", "limit": 10000, "statement_day": 22, "due_day": None}
        saved = client.put("/v1/finance/card", headers=AUTH, json=body).json()
        assert (saved["name"], saved["due_day"]) == ("Example Card", None)
        assert client.get("/v1/finance/card", headers=AUTH).json()["limit"] == 10000

    def test_rejects_bad_days(self, client, store):  # noqa: F811
        body = {"name": "Card", "limit": 10000, "statement_day": 32}
        assert client.put("/v1/finance/card", headers=AUTH, json=body).status_code == 422
