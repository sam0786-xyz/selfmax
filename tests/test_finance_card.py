"""Credit card settings, statement and due dates, and the card rules. All values are made up."""

from datetime import UTC, date, datetime

import pytest

from app.finance import card as cards
from app.finance.card import Card, CardIn, Emi, due_date, last_statement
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
    return [r.title for r in propose(summary_ or summary(), today, NOW, settings=[card_ or card()])]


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
    (bill,) = propose(summary(), date(2026, 12, 8), NOW, settings=[card()])
    assert bill.priority == "high" and "about ₹500" in bill.summary
    assert titles(date(2026, 12, 11)) == []  # past due: the next statement has not come yet


def test_no_bill_reminder_without_a_due_day_or_before_tracking():
    assert titles(date(2026, 12, 8), card_=card(due_day=None)) == []
    assert titles(date(2026, 12, 8), summary_=summary(tracking_since="2026-11-25T10:00:00+05:30")) == []  # 22 Nov statement predates it


def test_card_usage_over_30_percent():
    assert titles(date(2026, 12, 1), summary_=summary(available=7000)) == []  # exactly 30%
    (use,) = propose(summary(available=6500), date(2026, 12, 1), NOW, settings=[card()])
    assert use.title == "Example Card balance is ₹3,500, 35% of your limit"
    assert "under 30% (₹3,000)" in use.summary


def test_no_card_rules_without_settings_or_alerts():
    assert propose(summary(available=1000), date(2026, 12, 8), NOW) == []
    no_alerts = summary().model_copy(update={"card": None})
    assert propose(no_alerts, date(2026, 12, 8), NOW, settings=[card()]) == []


def test_summary_without_card_field_is_accepted():
    data = summary().model_dump(mode="json")
    del data["card"]
    assert FinanceSummary.model_validate(data).card is None


EMI = {"name": "X", "amount": 1, "months": 6, "booked_on": "2026-01-01"}


class TestRoutes:
    def test_empty_then_saved(self, client, store):  # noqa: F811
        assert client.get("/v1/finance/cards", headers=AUTH).json() == []
        body = {"name": " Example Card ", "limit": 10000, "statement_day": 22, "due_day": None, "revision": 0}
        saved = client.put("/v1/finance/cards/idfc", headers=AUTH, json=body).json()
        assert (saved["name"], saved["due_day"], saved["key"], saved["id"]) == ("Example Card", None, "idfc", "current")
        emi = {"name": " Phone ", "amount": 12000, "months": 6, "booked_on": "2026-10-01"}
        client.put("/v1/finance/cards/icici", headers=AUTH, json={**body, "name": "Other Card", "emis": [emi]})
        listed = client.get("/v1/finance/cards", headers=AUTH).json()
        assert [(c["card"]["key"], c["card"]["limit"]) for c in listed] == [("icici", 10000), ("idfc", 10000)]
        assert listed[0]["card"]["emis"][0]["name"] == "Phone"
        # 2 Dec in these tests: statements on 22 Oct and 22 Nov since 1 Oct
        assert listed[0]["emis"] == [{"name": "Phone", "months": 6, "billed": 2, "installment": 2000}]
        assert (listed[0]["emis_monthly"], listed[0]["emis_unbilled"]) == (2000, 8000)

    @pytest.mark.parametrize(
        "path, body",
        [
            ("idfc", {"name": "Card", "limit": 10000, "statement_day": 32, "revision": 0}),
            ("idfc", {"name": "Card", "limit": 10000, "statement_day": 2}),  # a page from before revisions
            ("other", {"name": "Card", "limit": 10000, "statement_day": 2, "revision": 0}),  # not a known card
            ("icici", {"name": "Card", "limit": 10000, "statement_day": 2, "revision": 0, "emis": [{**EMI, "months": 61}]}),
        ],
    )
    def test_rejects_bad_settings(self, client, store, path, body):  # noqa: F811
        assert client.put(f"/v1/finance/cards/{path}", headers=AUTH, json=body).status_code == 422


# --- Several cards, EMIs, payments. Made-up numbers: statement on the 18th, due on the 5th. ---

EMIS = [
    Emi(name="Laptop", amount=60000, months=6, booked_on=date(2026, 10, 12)),
    Emi(name="Phone", amount=30000, months=3, booked_on=date(2026, 11, 16)),
]


def icici(**changes) -> Card:
    settings = {"key": "icici", "id": "icici", "name": "Other Card", "limit": 100000, "statement_day": 18, "due_day": 5, "emis": EMIS}
    return card(**{**settings, **changes})


def icici_alerts(available, last_payment_on=None):
    return {
        "key": "icici", "available_limit": available, "available_limit_at": "2026-12-04T20:00:00+05:30", "spent_this_month": 400,
        "tracking_since": "2026-12-01T10:00:00+05:30", "total_limit": 100000, "last_payment_on": last_payment_on,
    }


def test_emi_installments_and_what_is_left():
    settings = icici()
    today = date(2026, 12, 4)  # statements on 18 Oct and 18 Nov so far
    assert [cards.billed(settings, e, today) for e in EMIS] == [2, 1]
    assert cards.unbilled(settings, today) == 40000 + 20000
    assert cards.on_statement(settings, date(2026, 12, 18)) == [(EMIS[0], 3), (EMIS[1], 2)]
    assert cards.on_statement(settings, date(2027, 4, 18)) == []  # both finished
    assert cards.unbilled(settings, date(2027, 4, 18)) == 0


def test_collect_reminder_from_the_statement_to_the_due_date():
    (collect,) = propose(summary(), date(2026, 12, 18), NOW, settings=[icici()])
    assert collect.title == "Collect about ₹20,000 for the EMIs on your Other Card"
    assert "Laptop 3 of 6, Phone 2 of 3" in collect.summary and "on 5 Jan" in collect.summary
    assert propose(summary(), date(2027, 1, 6), NOW, settings=[icici()]) == []  # past the due date
    assert propose(summary(), date(2026, 12, 18), NOW, settings=[icici(emis=[])]) == []


def test_card_use_names_the_emis_and_own_use():
    data = summary().model_dump(mode="json") | {"cards": [icici_alerts(available=39000)]}
    use = [r for r in propose(FinanceSummary.model_validate(data), date(2026, 12, 4), NOW, settings=[icici()]) if "balance" in r.title]
    (use,) = use
    assert use.title == "Other Card balance is ₹61,000, 61% of your limit"
    assert "About ₹60,000 of it is EMIs not yet billed" in use.summary and "your own use is about ₹1,000" in use.summary


def test_payment_alert_requires_confirmation():
    def bill_titles(last_payment_on):
        data = summary().model_dump(mode="json") | {"cards": [icici_alerts(available=99000, last_payment_on=last_payment_on)]}
        return [r.title for r in propose(FinanceSummary.model_validate(data), date(2027, 1, 2), NOW, settings=[icici(emis=[])])]

    assert bill_titles(None) == ["Pay your Other Card bill in full by 5 Jan"]
    assert bill_titles("2026-12-17") == ["Pay your Other Card bill in full by 5 Jan"]  # paid before the 18 Dec statement
    assert bill_titles("2026-12-20") == ["Verify your Other Card payment by 5 Jan"]


def test_older_cfo_sends_only_the_idfc_card():
    assert [c.key for c in summary().all_cards()] == ["idfc"]

