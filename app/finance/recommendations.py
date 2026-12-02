"""Finance recommendations, from fixed rules over the CFO's read-only summary and the income plan."""

import calendar
from datetime import date, datetime

from fastapi.concurrency import run_in_threadpool

from app.finance import client
from app.finance import income as plan
from app.finance.client import FinanceSummary
from app.finance.store import get_finance_store
from app.platform.recommendations import review
from app.platform.schemas import Domain, Evidence, Priority, Recommendation

PACE_FROM_DAY = 5  # earlier in the month, a daily pace says little
PACE_SHORT_DAYS = 2  # flag when the balance runs out at least this many days early


async def current(today: date, now: datetime) -> list[Recommendation]:
    """Raises client.FinanceUnavailable."""
    income = await run_in_threadpool(get_finance_store().income)
    return propose(await client.fetch_summary(), today, now, plan.view(income).total)


def _inr(amount: float) -> str:
    return f"₹{amount:,.0f}"


def propose(summary: FinanceSummary, today: date, now: datetime, income: int = 0) -> list[Recommendation]:
    evidence = [Evidence(source="finance/summary", description="Personal CFO summary", observed_at=summary.data_updated_at)]
    recommendations = []

    if summary.pending_review_count > 0:
        count = summary.pending_review_count
        recommendations.append(
            review(
                Domain.FINANCE,
                f"finance.review:{summary.month}:{count}",
                f"{count} bank transaction{'s' if count > 1 else ''} to review",
                "Open the Personal CFO and confirm or correct them, so spending categories stay accurate.",
                "The CFO marks a bank transaction for review when it cannot categorise it confidently.",
                evidence,
                now,
            )
        )

    spent = sum(summary.spending_by_category.values())
    days_elapsed = today.day
    if summary.spending_complete and summary.month == today.strftime("%Y-%m") and days_elapsed >= PACE_FROM_DAY and spent > 0:
        per_day = spent / days_elapsed
        week = today.isocalendar().week
        lasts = max(summary.current_balance, 0) / per_day
        short = summary.days_left - lasts
        if short >= PACE_SHORT_DAYS:
            recommendations.append(
                review(
                    Domain.FINANCE,
                    f"finance.pace:{summary.month}:w{week}",  # at most one a week while the pace holds
                    f"At this pace, your balance runs out about {short:.0f} days early",
                    f"You have spent {_inr(spent)} in {days_elapsed} days this month ({_inr(per_day)} a day). "
                    f"At that rate {_inr(summary.current_balance)} lasts about {lasts:.0f} days, and {summary.days_left} days are left.",
                    "Bank debits this month divided by the days so far, compared with the CFO balance and days left.",
                    evidence,
                    now,
                    priority=Priority.HIGH if summary.current_balance <= 0 else Priority.NORMAL,
                )
            )
        projected = per_day * calendar.monthrange(today.year, today.month)[1]
        if income > 0 and projected > income:
            recommendations.append(
                review(
                    Domain.FINANCE,
                    f"finance.over_income:{summary.month}:w{week}",  # at most one a week while the pace holds
                    f"At this pace, you spend about {_inr(projected - income)} more than you earn this month",
                    f"You have spent {_inr(spent)} in {days_elapsed} days ({_inr(per_day)} a day). "
                    f"At that rate the month comes to about {_inr(projected)}, against {_inr(income)} of income.",
                    "Bank debits this month divided by the days so far, times the days in the month, compared with your income plan.",
                    evidence,
                    now,
                )
            )
    return recommendations
