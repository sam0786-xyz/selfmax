"""Finance recommendations, from fixed rules over the CFO's read-only summary, the income plan, the card settings,
and money held for parents."""

import calendar
from datetime import date, datetime

from fastapi.concurrency import run_in_threadpool

from app.finance import client, parents
from app.finance import income as plan
from app.finance.card import Card, due_date, last_statement
from app.finance.client import CardSummary, FinanceSummary
from app.finance.store import get_finance_store
from app.platform.recommendations import review
from app.platform.schemas import Domain, Evidence, Priority, Recommendation

PACE_FROM_DAY = 5  # earlier in the month, a daily pace says little
PACE_SHORT_DAYS = 2  # flag when the balance runs out at least this many days early
BILL_NOTICE_DAYS = 5  # remind about the card bill from this many days before it is due
BILL_URGENT_DAYS = 2  # high priority from this many days before
CARD_USE_SHARE = 0.30  # card balance above this share of the limit is flagged
OWED_URGENT_DAYS = 30  # money owed to parents for longer than this is high priority


async def current(today: date, now: datetime) -> list[Recommendation]:
    """Raises client.FinanceUnavailable."""
    store = get_finance_store()
    income, card, entries = await run_in_threadpool(lambda: (store.income(), store.card(), store.parents_entries()))
    return propose(await client.fetch_summary(), today, now, plan.view(income).total, card) + owed_to_parents(entries, today, now)


def _inr(amount: float) -> str:
    return f"₹{amount:,.0f}"


def propose(summary: FinanceSummary, today: date, now: datetime, income: int = 0, card: Card | None = None) -> list[Recommendation]:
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
    if card is not None and summary.card is not None:
        recommendations += _card(card, summary.card, today, now)
    return recommendations


def _card(card: Card, alerts: CardSummary, today: date, now: datetime) -> list[Recommendation]:
    evidence = [Evidence(source="finance/card", description="Latest card alert read by the CFO", observed_at=alerts.available_limit_at)]
    balance = card.limit - alerts.available_limit
    statement = last_statement(card, today)
    due = due_date(card, statement)
    recommendations = []

    # Only statements after the CFO started reading alerts: an earlier "statement" may predate the card.
    if due is not None and alerts.tracking_since.date() < statement and 0 <= (due - today).days <= BILL_NOTICE_DAYS:
        recommendations.append(
            review(
                Domain.FINANCE,
                f"finance.card_bill:{statement}",
                f"Pay your {card.name} bill in full by {due.day} {due:%b}",
                f"Pay the total amount due on the {statement.day} {statement:%b} statement (in the card's app), not just the minimum. "
                f"The card's balance today is about {_inr(max(balance, 0))}, including anything spent since the statement.",
                "Paying the full statement balance by the due date avoids interest and late fees, and builds your repayment record. "
                f"Dates from your card settings: statement on day {card.statement_day}, due on day {card.due_day}.",
                evidence,
                now,
                priority=Priority.HIGH if (due - today).days <= BILL_URGENT_DAYS else Priority.NORMAL,
            )
        )

    if balance > card.limit * CARD_USE_SHARE:
        recommendations.append(
            review(
                Domain.FINANCE,
                f"finance.card_use:{statement}",  # at most once a statement cycle
                f"Card balance is {_inr(balance)}, {balance / card.limit:.0%} of your limit",
                f"Keeping it under {CARD_USE_SHARE:.0%} ({_inr(card.limit * CARD_USE_SHARE)}) is better for your credit score. "
                "Use the card less until the statement, or pay part of the balance now.",
                f"Your {_inr(card.limit)} limit minus the available limit in the latest card alert ({_inr(alerts.available_limit)}).",
                evidence,
                now,
            )
        )
    return recommendations


def owed_to_parents(entries: list[parents.Entry], today: date, now: datetime) -> list[Recommendation]:
    view = parents.view(entries)
    if view.owed <= 0 or view.owed_since is None:
        return []
    year, week, _ = today.isocalendar()
    days = (today - view.owed_since).days
    return [
        review(
            Domain.FINANCE,
            f"finance.parents_owed:{year}-w{week}",  # at most one a week while something is owed
            f"Put back {_inr(view.owed)} of your parents' money",
            f"You took {_inr(view.owed)} of the money you keep for your parents for yourself, the oldest part on "
            f"{view.owed_since.day} {view.owed_since:%b}. Put it back from your next income before spending or investing more, "
            "then record it as paid back.",
            f"Your entries under Parents' money: {_inr(view.held)} is theirs, {_inr(view.owed)} of it taken and not yet put back.",
            [Evidence(source="finance/parents", description="Parents' money entries", observed_at=None)],
            now,
            priority=Priority.HIGH if days > OWED_URGENT_DAYS else Priority.NORMAL,
        )
    ]
