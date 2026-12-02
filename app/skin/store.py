"""Firestore storage for Skin. The Skin module owns the `skin_*` collections;
no other module reads or writes them."""

from datetime import date

from google.cloud import firestore as fs

from app.platform import firestore
from app.skin.ingredients import SavedExplanation
from app.skin.observations import Observation
from app.skin.routines import Product, RoutineLog, Routines

PRODUCTS = "skin_products"
ROUTINES = "skin_routines"
LOGS = "skin_logs"
OBSERVATIONS = "skin_observations"
EXPLANATIONS = "skin_ingredients"


class SkinStore:
    def _products(self):
        return firestore.client().collection(PRODUCTS)

    def _logs(self):
        return firestore.client().collection(LOGS)

    def _observations(self):
        return firestore.client().collection(OBSERVATIONS)

    def _routines(self):
        return firestore.client().collection(ROUTINES).document("current")

    def products(self) -> list[Product]:
        return [Product.model_validate(doc.to_dict()) for doc in self._products().stream()]

    def put_product(self, product: Product) -> None:
        self._products().document(product.id).set(product.model_dump(mode="json"))

    def delete_product(self, product_id: str) -> None:
        self._products().document(product_id).delete()

    def routines(self) -> Routines:
        snapshot = self._routines().get()
        return Routines.model_validate(snapshot.to_dict()) if snapshot.exists else Routines()

    def put_routines(self, routines: Routines) -> None:
        self._routines().set(routines.model_dump(mode="json"))

    def logs_since(self, since: date) -> list[RoutineLog]:
        query = self._logs().where(filter=fs.FieldFilter("logged_on", ">=", since.isoformat()))
        return [RoutineLog.model_validate(doc.to_dict()) for doc in query.stream()]

    def put_log(self, log: RoutineLog) -> None:
        self._logs().document(log.id).set(log.model_dump(mode="json"))

    def delete_log(self, log_id: str) -> bool:
        document = self._logs().document(log_id)
        if not document.get().exists:
            return False
        document.delete()
        return True

    def observations_since(self, since: date) -> list[Observation]:
        query = self._observations().where(filter=fs.FieldFilter("observed_on", ">=", since.isoformat()))
        return [Observation.model_validate(doc.to_dict()) for doc in query.stream()]

    def put_observation(self, observation: Observation) -> None:
        self._observations().document(observation.id).set(observation.model_dump(mode="json"))

    def delete_observation(self, observation_id: str) -> bool:
        document = self._observations().document(observation_id)
        if not document.get().exists:
            return False
        document.delete()
        return True

    def explanations(self) -> dict[str, SavedExplanation]:
        saved = [SavedExplanation.model_validate(doc.to_dict()) for doc in firestore.client().collection(EXPLANATIONS).stream()]
        return {s.key: s for s in saved}

    def put_explanation(self, explanation: SavedExplanation) -> None:
        firestore.client().collection(EXPLANATIONS).document(explanation.id).set(explanation.model_dump(mode="json"))


def get_skin_store() -> SkinStore:
    return SkinStore()
