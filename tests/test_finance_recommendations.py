from datetime import UTC, date, datetime

from app.finance.client import FinanceSummary
from app.finance.recommendations import propose

NOW = datetime(2026, 12, 10, 9, tzinfo=UTC)


def summary(**changes):
    base = {
        "schema_version": 1, "current_balance": 6000, "days_left": 21, "month": "2026-12",
        "spending_by_category": {"Food": 3000}, "spending_complete": True, "pending_review_count": 0,
        "data_updated_at": "2026-12-10T09:00:00+05:30",
    }
    return FinanceSummary.model_validate({**base, **changes})


def titles(summary_, today=date(2026, 12, 10)):
    return [r.title for r in propose(summary_, today, NOW)]


def test_nothing_to_say():
    assert titles(summary()) == []  # 300/day, 6000 lasts 20 days of 21: within the margin


def test_transactions_to_review():
    assert titles(summary(pending_review_count=1)) == ["1 bank transaction to review"]
    assert titles(summary(pending_review_count=3)) == ["3 bank transactions to review"]


def test_pace_runs_out_early():
    (pace,) = propose(summary(current_balance=3000), date(2026, 12, 10), NOW)
    assert pace.title == "At this pace, your balance runs out about 11 days early"
    assert "₹3,000 in 10 days" in pace.summary and "₹300 a day" in pace.summary
    assert pace.priority == "normal"


def test_pace_when_balance_is_gone_is_high_priority():
    (pace,) = propose(summary(current_balance=-200), date(2026, 12, 10), NOW)
    assert pace.priority == "high"


def test_pace_is_skipped_when_unreliable():
    assert titles(summary(current_balance=100), today=date(2026, 12, 4)) == []  # too early in the month
    assert titles(summary(current_balance=100, spending_complete=False)) == []  # CFO no longer holds all debits
    assert titles(summary(current_balance=100, month="2026-11")) == []  # stale month
    assert titles(summary(current_balance=100, spending_by_category={})) == []


def test_spending_more_than_income():
    # 3000 in 10 days is 300 a day: 9300 over December's 31 days
    (over,) = propose(summary(), date(2026, 12, 10), NOW, income=9000)
    assert over.title == "At this pace, you spend about ₹300 more than you earn this month"
    assert "about ₹9,300, against ₹9,000 of income" in over.summary
    assert titles_with_income(9300) == []
    assert titles_with_income(0) == []  # no income plan


def titles_with_income(income):
    return [r.title for r in propose(summary(), date(2026, 12, 10), NOW, income=income)]
