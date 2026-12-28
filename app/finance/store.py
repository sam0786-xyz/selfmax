"""Firestore storage for Finance. The Finance module owns the `finance_*` collections;
no other module reads or writes them. Bank transactions and the balance stay in the CFO."""

from google.api_core.exceptions import AlreadyExists, FailedPrecondition
from google.cloud import firestore as fs

from app.finance.card import Card
from app.finance.income import Income, Plan
from app.finance.investments import HOLDING, Deposit, Fund, PriceCache, Stock
from app.finance.parents import Entry, OnHand
from app.platform import firestore

INCOME = "finance_income"
HOLDINGS = "finance_holdings"
PRICES = "finance_prices"
CARD = "finance_card"
PARENTS = "finance_parents"
PARENTS_ON_HAND = "finance_parents_on_hand"


class FinanceStore:
    def _holdings(self):
        return firestore.client().collection(HOLDINGS)

    def plan(self) -> Plan:
        doc = firestore.client().collection(INCOME).document("plan").get()
        return Plan.model_validate(doc.to_dict()) if doc.exists else Plan()

    def put_plan(self, plan: Plan):
        firestore.client().collection(INCOME).document("plan").set(plan.model_dump(mode="json"))

    def income(self) -> Income | None:
        snapshot = firestore.client().collection(INCOME).document("current").get()
        return Income.model_validate(snapshot.to_dict()) if snapshot.exists else None

    def put_income(self, income: Income) -> None:
        firestore.client().collection(INCOME).document("current").set(income.model_dump(mode="json"))

    def cards(self) -> list[Card]:
        return [Card.model_validate(doc.to_dict()) for doc in firestore.client().collection(CARD).stream()]

    def replace_card(self, card: Card, previous: Card | None) -> bool:
        """Save the card, or return False if the stored one is no longer ``previous``. The only way a card is written."""
        # The IDFC card was saved as "current" before there were several cards.
        ref = firestore.client().collection(CARD).document("current" if card.key == "idfc" else card.key)
        doc = ref.get()
        if (Card.model_validate(doc.to_dict()) if doc.exists else None) != previous:
            return False
        try:
            if doc.exists:
                ref.update(card.model_dump(mode="json"), option=fs.LastUpdateOption(doc.update_time))
            else:
                ref.create(card.model_dump(mode="json"))
        except (AlreadyExists, FailedPrecondition):
            return False
        return True

    def holdings(self) -> list[Stock | Fund | Deposit]:
        return [HOLDING.validate_python(doc.to_dict()) for doc in self._holdings().stream()]

    def put_holding(self, holding: Stock | Fund | Deposit) -> None:
        self._holdings().document(holding.id).set(holding.model_dump(mode="json"))

    def replace_holding(self, old, updated) -> bool:
        ref = self._holdings().document(old.id)
        doc = ref.get()
        if not doc.exists or HOLDING.validate_python(doc.to_dict()) != old:
            return False
        try:
            ref.update(updated.model_dump(mode="json"), option=fs.LastUpdateOption(doc.update_time))
        except FailedPrecondition:
            return False
        return True

    def delete_holding(self, holding_id: str) -> bool:
        document = self._holdings().document(holding_id)
        if not document.get().exists:
            return False
        document.delete()
        return True

    def parents_entries(self) -> list[Entry]:
        return [Entry.model_validate(doc.to_dict()) for doc in firestore.client().collection(PARENTS).stream()]

    def put_parents_entry(self, entry: Entry) -> None:
        firestore.client().collection(PARENTS).document(entry.id).set(entry.model_dump(mode="json"))

    def delete_parents_entry(self, entry_id: str) -> bool:
        document = firestore.client().collection(PARENTS).document(entry_id)
        if not document.get().exists:
            return False
        document.delete()
        return True

    def parents_on_hand(self) -> OnHand | None:
        snapshot = firestore.client().collection(PARENTS_ON_HAND).document("current").get()
        return OnHand.model_validate(snapshot.to_dict()) if snapshot.exists else None

    def put_parents_on_hand(self, on_hand: OnHand) -> None:
        firestore.client().collection(PARENTS_ON_HAND).document("current").set(on_hand.model_dump(mode="json"))

    def prices(self) -> PriceCache | None:
        snapshot = firestore.client().collection(PRICES).document("latest").get()
        return PriceCache.model_validate(snapshot.to_dict()) if snapshot.exists else None

    def put_prices(self, cache: PriceCache) -> None:
        firestore.client().collection(PRICES).document("latest").set(cache.model_dump(mode="json"))


def get_finance_store() -> FinanceStore:
    return FinanceStore()
