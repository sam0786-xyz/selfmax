"""What is owed on each card statement: emailed payments, typed ones, and the user's answers. All values are made up.
Statements are made on the 22nd and due on the 10th; it is 2 Dec, so the latest statement is 22 Nov."""

from datetime import date

import pytest

from app.finance import card as cards
from app.finance import client as finance_client
from app.finance.card import Payment, Statement
from app.finance.recommendations import propose
from tests.conftest import AUTH
from tests.test_finance_card import NOW, card, summary
from tests.test_finance_investments import store  # noqa: F401

TODAY = date(2026, 12, 2)
URL = "/v1/finance/cards/idfc"
SETTINGS = {"name": "Example Card", "limit": 10000, "statement_day": 22, "due_day": 10}
OCT = {"statement_on": "2026-10-22", "due_on": "2026-11-10"}
NOV = {"statement_on": "2026-11-22", "due_on": "2026-12-10"}


def payment(key, rupees, day="2026-11-25"):
    return {"id": key, "paid_on": day, "amount_paise": round(rupees * 100)}


class Card:
    """The card as the browser sees it, with whatever payments the CFO sends."""

    def __init__(self, client, store, monkeypatch):  # noqa: F811
        self.client, self.store, self.sent, self.monkeypatch = client, store, [], monkeypatch
        self.connect()
        assert client.put(URL, headers=AUTH, json={**SETTINGS, "revision": 0}).is_success

    def connect(self, working=True):
        async def fetch():
            if not working:
                raise finance_client.FinanceUnavailable("test")
            return summary(card_payments={"idfc": self.sent})

        self.monkeypatch.setattr(finance_client, "fetch_summary", fetch)

    def view(self):
        (view,) = self.client.get("/v1/finance/cards", headers=AUTH).json()
        return view

    def bill(self, statement=NOV):
        return next(b for b in self.view()["bills"] if b["statement_on"] == statement["statement_on"])

    def save(self, statement, amount, other=0, revision=None):
        revision = self.view()["card"]["revision"] if revision is None else revision
        body = {**statement, "amount": amount, "other": other, "revision": revision}
        return self.client.put(URL + "/statement", headers=AUTH, json=body)

    def answer(self, key, statement, included=False, revision=None):
        revision = self.view()["card"]["revision"] if revision is None else revision
        body = {"statement_on": statement and statement["statement_on"], "included": included, "revision": revision}
        return self.client.put(f"{URL}/payments/{key}", headers=AUTH, json=body)

    def titles(self, day=date(2026, 12, 8)):
        data = summary(card_payments={"idfc": self.sent})
        return [(r.title, r.priority) for r in propose(data, day, NOW, settings=self.store.cards())]


@pytest.fixture
def my(client, store, monkeypatch):  # noqa: F811
    return Card(client, store, monkeypatch)


def state(bill):
    return bill["status"], bill["paid_paise"], bill["left_paise"]


def test_partial_then_full_to_the_paisa(my):
    assert my.save(NOV, 1234.56).is_success
    assert state(my.bill()) == ("due", 0, 123456)
    my.sent = [payment("a", 1000)]
    assert state(my.bill()) == ("partial", 100000, 23456)
    my.sent.append(payment("b", 234.55, "2026-12-01"))
    assert state(my.bill()) == ("partial", 123455, 1)  # one paisa short is not paid
    my.sent.append(payment("c", 1, "2026-12-01"))
    assert state(my.bill()) == ("paid", 123555, 0) and my.bill()["excess_paise"] == 99
    assert my.titles() == []


def test_two_equal_payments_on_one_day_both_count(my):
    my.save(NOV, 10000)
    my.sent = [payment("a", 5000), payment("b", 5000)]
    assert state(my.bill()) == ("paid", 1000000, 0)


@pytest.mark.parametrize("emailed, included, paid", [(5000, True, 5000), (5000, False, 10000), (3000, True, 5000), (3000, False, 8000)])
def test_a_typed_payment_makes_an_emailed_one_a_question(my, emailed, included, paid):
    my.save(NOV, 10000, other=5000)
    my.sent = [payment("a", emailed)]
    assert state(my.bill()) == ("verify", 500000, 500000)  # not counted until answered
    assert my.titles() == [("Verify your Example Card payment", "normal")]
    assert my.answer("a", NOV, included).is_success
    assert my.bill()["paid_paise"] == paid * 100
    assert my.bill()["status"] == ("paid" if paid == 10000 else "partial")


def test_typing_more_after_an_emailed_payment_keeps_it_counted(my):
    my.save(NOV, 10000)
    my.sent = [payment("a", 5000)]
    my.view()
    my.save(NOV, 10000, other=2000)
    assert state(my.bill()) == ("partial", 700000, 300000)


def test_included_payments_cannot_exceed_what_was_typed(my):
    my.save(NOV, 10000, other=1000)
    my.sent = [payment("a", 3000)]
    assert my.answer("a", NOV, included=True).status_code == 422
    my.save(NOV, 10000, other=3000)
    assert my.answer("a", NOV, included=True).is_success
    assert my.save(NOV, 10000, other=100).status_code == 422


def test_payment_before_the_bill_is_saved(my):
    my.sent = [payment("a", 3000)]
    bill = my.bill()
    assert (bill["status"], bill["amount"], bill["left_paise"]) == ("verify", None, None)
    assert my.titles() == [("Verify your Example Card payment", "normal")]
    my.save(NOV, 3000)
    assert state(my.bill()) == ("paid", 300000, 0)


def test_payment_on_the_statement_date_is_a_question_even_with_no_older_bill(my):
    my.save(NOV, 3000)
    my.sent = [payment("a", 3000, "2026-11-22")]  # it may have been made before the statement was
    assert my.bill()["status"] == "verify"


def test_payment_on_the_statement_date_is_a_question(my):
    my.save(OCT, 3000)
    my.save(NOV, 3000)
    my.sent = [payment("a", 3000, "2026-11-22")]
    assert my.bill()["status"] == "verify"
    assert my.answer("a", OCT).is_success
    assert (my.bill(OCT)["status"], my.bill(NOV)["status"]) == ("paid", "due")


def test_payment_while_an_older_bill_is_open_is_a_question_and_settles_only_one(my):
    my.save(OCT, 3000)
    my.save(NOV, 3000)
    my.sent = [payment("a", 3000)]
    assert (my.bill(OCT)["status"], my.bill(NOV)["status"]) == ("due", "verify")
    assert ("Example Card · ₹3,000 overdue", "high") in my.titles()
    my.answer("a", OCT)
    assert (my.bill(OCT)["status"], my.bill(NOV)["status"]) == ("paid", "due")
    my.answer("a", NOV)  # a changed answer moves it
    assert (my.bill(OCT)["status"], my.bill(NOV)["status"]) == ("due", "paid")
    my.answer("a", None)
    assert (my.bill(OCT)["status"], my.bill(NOV)["status"]) == ("due", "due")
    assert [p["use"] for p in my.bill(NOV)["payments"]] == ["ignored"]


def test_a_late_payment_for_an_older_bill_when_its_own_cycle_has_no_bill(my):
    my.save(OCT, 3000)
    my.client.put(URL, headers=AUTH, json={**SETTINGS, "due_day": None, "revision": my.view()["card"]["revision"]})
    my.sent = [payment("a", 3000)]
    assert my.bill(OCT)["status"] == "verify"


def test_settled_bill_stays_settled_when_the_cfo_forgets_or_is_down(my):
    my.save(NOV, 3000)
    my.sent = [payment("a", 3000)]
    assert my.bill()["status"] == "paid"
    my.sent = [payment(f"n{i}", 10, "2026-12-01") for i in range(24)]  # the CFO keeps 24
    assert my.bill()["status"] == "paid"
    my.connect(working=False)
    assert my.bill()["status"] == "paid" and my.view()["payments_known"] is False


def test_an_unreachable_or_older_cfo_is_not_reported_as_unpaid_for_certain(my):
    my.save(NOV, 3000)
    assert my.view()["payments_known"] is True
    my.connect(working=False)
    assert my.view()["payments_known"] is False


def test_old_tabs_cannot_overwrite_a_newer_save(my):
    my.save(NOV, 3000)
    old = my.view()["card"]["revision"]
    my.sent = [payment("a", 1000)]
    my.view()  # recorded automatically: that is a save too
    stored = my.store.cards()
    results = [
        my.save(NOV, 9, revision=old), my.answer("a", None, revision=old),
        my.client.put(URL, headers=AUTH, json={**SETTINGS, "limit": 9, "revision": old}),
    ]
    assert [r.status_code for r in results] == [409, 409, 409]
    assert results[0].json()["message"] == "This card changed. Refresh and try again."
    assert my.store.cards() == stored


def test_automatic_matching_starts_again_from_a_newer_save(my, monkeypatch):
    my.save(NOV, 3000)
    replace, raced = my.store.replace_card, []

    def race(updated, previous):
        if not raced:
            raced.append(True)
            newer = previous.model_copy(update={"limit": 7777, "revision": previous.revision + 1})
            assert replace(newer, previous)
        return replace(updated, previous)

    monkeypatch.setattr(my.store, "replace_card", race)
    my.sent = [payment("a", 3000)]
    assert my.bill()["status"] == "paid"
    (saved,) = my.store.cards()
    assert saved.limit == 7777 and list(saved.allocations) == ["a"]


def test_reading_again_changes_nothing(my):
    my.save(NOV, 3000)
    my.sent = [payment("a", 1000)]
    first = my.view()
    assert my.view() == first


def test_settings_keep_statements_and_payments(my):
    my.save(NOV, 3000)
    my.sent = [payment("a", 3000)]
    my.client.put(URL, headers=AUTH, json={**SETTINGS, "limit": 20000, "revision": my.view()["card"]["revision"]})
    assert my.bill()["status"] == "paid" and my.view()["card"]["limit"] == 20000


def test_unknown_payments_and_unsaved_bills_are_refused(my):
    my.save(NOV, 3000)
    my.sent = [payment("a", 3000, "2026-11-22")]
    assert my.answer("other", NOV).status_code == 404
    assert my.answer("a", OCT).status_code == 422
    assert my.save({**NOV, "statement_on": "2027-01-22", "due_on": "2027-02-10"}, 1).status_code == 422
    assert my.save(NOV, 3000, other=3001).status_code == 422


def test_reminders_say_what_the_bill_says(my):
    my.save(NOV, 1234.56)
    my.sent = [payment("a", 1000)]
    left = my.bill()["left_paise"]
    assert left == 23456 and my.titles() == [("Example Card · ₹234.56 due 10 Dec", "high")]
    assert my.titles(date(2026, 12, 11)) == [("Example Card · ₹234.56 overdue", "high")]


def test_a_card_with_payments_but_no_alerts_is_still_reminded():
    saved = card(statements=[Statement(statement_on=date(2026, 11, 22), due_on=date(2026, 12, 10), amount=500)])
    data = summary(card=None, card_payments={"idfc": [payment("a", 100)]})
    settled = cards.allocate(saved, [Payment(**payment("a", 100))], TODAY)
    assert [r.title for r in propose(data, date(2026, 12, 8), NOW, settings=[settled])] == ["Example Card · ₹400 due 10 Dec"]
