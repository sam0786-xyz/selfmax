"""Finance recommendations, from fixed rules over the CFO's read-only summary, the income plan, the card settings,
and money held for parents."""

import calendar
from datetime import date, datetime, timedelta

from fastapi.concurrency import run_in_threadpool

from app.finance import card as cards
from app.finance import client, parents
from app.finance import income as plan
from app.finance.card import Bill, Card, Status, due_date, last_statement
from app.finance.client import CardSummary, FinanceSummary
from app.finance.store import get_finance_store
from app.platform.recommendations import review
from app.platform.schemas import Domain, Evidence, Priority, Recommendation

PACE_FROM_DAY = 5  # earlier in the month, a daily pace says little
PACE_SHORT_DAYS = 2  # flag when the balance runs out at least this many days early
BILL_NOTICE_DAYS = 5  # remind about the card bill from this many days before it is due
BILL_URGENT_DAYS = 2  # high priority from this many days before
COLLECT_DAYS_IF_NO_DUE_DAY = 15  # how long the EMI collection reminder runs when the due day is not known
CARD_USE_SHARE = 0.30  # card balance above this share of the limit is flagged
OWED_URGENT_DAYS = 30  # still owing parents this long after the amount on hand was entered: high priority


async def current(today: date, now: datetime) -> list[Recommendation]:
    """Raises client.FinanceUnavailable."""
    store = get_finance_store()
    summary = await client.fetch_summary()
    income, settings, entries, on_hand = await run_in_threadpool(
        lambda: (store.income(), cards.settle(store, summary.card_payments, today), store.parents_entries(), store.parents_on_hand())
    )
    proposed = propose(summary, today, now, plan.view(income).total, settings)
    return proposed + owed_to_parents(entries, on_hand, today, now)


def _inr(amount: float) -> str:
    return f"₹{amount:,.0f}"


def propose(summary: FinanceSummary, today: date, now: datetime, income: int = 0, settings: list[Card] = ()) -> list[Recommendation]:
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
    if summary.personal_spending_by_category is not None:
        spent = sum(summary.personal_spending_by_category.values()) + sum(c.spent_this_month for c in summary.all_cards())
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
                    "Personal spending this month divided by the days so far, compared with the CFO balance and days left.",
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
                    "Personal spending this month divided by the days so far, times the days in the month, compared with your income plan.",
                    evidence,
                    now,
                )
            )
    alerts = {c.key: c for c in summary.all_cards()}
    for card in settings:
        recommendations += _collect_emis(card, today, now)
        payments = None if summary.card_payments is None else summary.card_payments.get(card.key, [])
        bills = cards.bills(card, payments, today)
        for bill in bills:
            recommendations += _bill(card, bill, today, now)
        if card.key in alerts:
            unsaved = next((b for b in bills if b.amount is None), None)
            recommendations += _card(card, alerts[card.key], unsaved, payments is not None, today, now)
    return recommendations


def _rupees(paise: int) -> str:
    return f"₹{paise // 100:,}" + (f".{paise % 100:02}" if paise % 100 else "")


def _bill(card: Card, bill: Bill, today: date, now: datetime) -> list[Recommendation]:
    evidence = [Evidence(source="finance/card", description="Saved statement and emailed payments", observed_at=None)]
    key = f"finance.statement:{card.key}:{bill.statement_on}"
    if bill.status == Status.VERIFY:
        payment = next(p for p in bill.payments if p.use == "ask")
        seen = f"{_rupees(payment.amount_paise)} was paid on {payment.paid_on.day} {payment.paid_on:%b}."
        ask = "Enter the bill in Money to check it is paid in full." if bill.amount is None else "Say in Money which bill it was for."
        return [review(
            Domain.FINANCE, f"{key}:verify:{payment.id}", f"Verify your {card.name} payment", f"{seen} {ask}",
            "The bank emailed a payment that cannot be matched to a bill with certainty.", evidence, now,
        )]
    days = (bill.due_on - today).days
    if bill.amount is None or bill.status == Status.PAID or days > 7:
        return []
    stage = days if days in (7, 3, 1, 0) else "late" if days < 0 else "open"
    return [review(
        Domain.FINANCE, f"{key}:{stage}",
        f"{card.name} · {_rupees(bill.left_paise)} {'overdue' if days < 0 else 'due ' + bill.due_on.strftime('%d %b')}",
        f"Payments so far total {_rupees(bill.paid_paise)}. Check the remaining balance in Bills.",
        "The bill saved in Money, less the payments recorded for it.",
        evidence, now, priority=Priority.HIGH if days <= 2 else Priority.NORMAL,
    )]


def _collect_emis(card: Card, today: date, now: datetime) -> list[Recommendation]:
    """Someone else pays the user for EMIs on the card: ask for this statement's installments before the bill is due."""
    statement = last_statement(card, today)
    due = due_date(card, statement)
    until = due if due is not None else statement + timedelta(days=COLLECT_DAYS_IF_NO_DUE_DAY)
    installments = cards.on_statement(card, statement)
    if not installments or today > until:
        return []
    total = sum(cards.installment(e) for e, _ in installments)
    listed = ", ".join(f"{e.name} {n} of {e.months}" for e, n in installments)
    return [
        review(
            Domain.FINANCE,
            f"finance.card_emi_collect:{card.key}:{statement}",  # once a statement
            f"Collect about {_inr(total)} for the EMIs on your {card.name}",
            f"The {statement.day} {statement:%b} statement bills {listed}. Get it before paying the bill"
            + (f" on {due.day} {due:%b}." if due else ".")
            + " Interest and GST, if any, are billed on top: check the statement.",
            "Each EMI's amount divided by its months, from the EMIs in your card settings.",
            [Evidence(source="finance/card", description="Card settings", observed_at=None)],
            now,
        )
    ]


def _card(
    card: Card, alerts: CardSummary, unsaved: Bill | None, payments_known: bool, today: date, now: datetime
) -> list[Recommendation]:
    evidence = [Evidence(source="finance/card", description="Latest card alert read by the CFO", observed_at=alerts.available_limit_at)]
    balance = card.limit - alerts.available_limit
    statement = last_statement(card, today)
    due = due_date(card, statement)
    recommendations = []
    # An older CFO says only when the latest payment was; otherwise `_bill` has already asked about a payment.
    payment_seen = not payments_known and alerts.last_payment_on is not None and alerts.last_payment_on > statement
    reminds = unsaved is not None and unsaved.status == Status.DUE

    # Only statements after the CFO started reading alerts: an earlier "statement" may predate the card.
    if due is not None and reminds and alerts.tracking_since.date() < statement and 0 <= (due - today).days <= BILL_NOTICE_DAYS:
        recommendations.append(
            review(
                Domain.FINANCE,
                f"finance.card_bill:{statement}" if card.key == "idfc" else f"finance.card_bill:{card.key}:{statement}",
                (f"Verify your {card.name} payment by {due.day} {due:%b}" if payment_seen
                 else f"Pay your {card.name} bill in full by {due.day} {due:%b}"),
                f"Pay the total amount due on the {statement.day} {statement:%b} statement (in the card's app), not just the minimum. "
                f"The card's balance today is about {_inr(max(balance, 0))}, including anything spent since the statement.",
                "Paying the full statement balance by the due date avoids interest and late fees, and builds your repayment record. "
                f"Dates from your card settings: statement on day {card.statement_day}, due on day {card.due_day}.",
                evidence,
                now,
                priority=Priority.HIGH if (due - today).days <= BILL_URGENT_DAYS and not payment_seen else Priority.NORMAL,
            )
        )

    if balance > card.limit * CARD_USE_SHARE:
        emis = cards.unbilled(card, today)
        if emis > 0:
            advice = (
                f"About {_inr(emis)} of it is EMIs not yet billed, which someone else pays you for; your own use is about "
                f"{_inr(max(balance - emis, 0))}. The whole balance still counts on the card holder's credit report, "
                "so keep your own spending on this card low until the EMIs are paid down."
            )
        else:
            advice = "Use the card less until the statement, or pay part of the balance now."
        recommendations.append(
            review(
                Domain.FINANCE,
                f"finance.card_use:{statement}" if card.key == "idfc" else f"finance.card_use:{card.key}:{statement}",  # once a cycle
                f"{card.name} balance is {_inr(balance)}, {balance / card.limit:.0%} of your limit",
                f"Keeping it under {CARD_USE_SHARE:.0%} ({_inr(card.limit * CARD_USE_SHARE)}) is better for your credit score. " + advice,
                f"Your {_inr(card.limit)} limit minus the available limit in the latest card alert ({_inr(alerts.available_limit)}).",
                evidence,
                now,
            )
        )
    return recommendations


def owed_to_parents(entries: list[parents.Entry], on_hand: parents.OnHand | None, today: date, now: datetime) -> list[Recommendation]:
    view = parents.view(entries, on_hand)
    if not view.owed or view.on_hand_on is None:
        return []
    year, week, _ = today.isocalendar()
    since = view.on_hand_on
    return [
        review(
            Domain.FINANCE,
            f"finance.parents_owed:{year}-w{week}",  # at most one a week while something is owed
            f"Put back {_inr(view.owed)} of your parents' money",
            f"{_inr(view.held)} is theirs and you have {_inr(view.on_hand)} of it (as of {since.day} {since:%b}). "
            "Put the rest back from your next income before spending or investing more, then update what you have.",
            f"Parents' money: {_inr(view.held)} is theirs, less the {_inr(view.on_hand)} you said you have.",
            [Evidence(source="finance/parents", description="Parents' money entries and the amount on hand", observed_at=None)],
            now,
            priority=Priority.HIGH if (today - since).days > OWED_URGENT_DAYS else Priority.NORMAL,
        )
    ]
