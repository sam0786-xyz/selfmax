"""Firestore storage for Body records. The Body module owns the `body_*`
collections; no other module reads or writes them."""

from google.api_core.exceptions import AlreadyExists, FailedPrecondition
from google.cloud import firestore as fs

from app.body.checkins import CheckIn
from app.body.meals import Meal, Targets
from app.body.recovery import Reading
from app.body.workouts import TrainingProfile, Workout
from app.platform import firestore
from app.platform.schemas import Record

WORKOUTS = "body_workouts"
MEALS = "body_meals"
CHECKINS = "body_checkins"
SETTINGS = "body_settings"


class DatedStore[R: Record]:
    """Records with a date field, listed newest first (ties by creation time)."""

    def __init__(self, collection: str, record_type: type[R], date_field: str):
        self.collection, self.record_type, self.date_field = collection, record_type, date_field

    def _ref(self) -> fs.CollectionReference:
        return firestore.client().collection(self.collection)

    def add(self, record: R) -> None:
        self._ref().document(record.id).set(record.model_dump(mode="json"))

    def replace(self, record: R, previous: R | None) -> bool:
        """Commit only if the record has not changed since the client revision check."""
        ref = self._ref().document(record.id)
        try:
            if previous is None:
                ref.create(record.model_dump(mode="json"))
            else:
                doc = ref.get()
                if not doc.exists or self.record_type.model_validate(doc.to_dict()) != previous:
                    return False
                ref.update(record.model_dump(mode="json"), option=fs.LastUpdateOption(doc.update_time))
        except (AlreadyExists, FailedPrecondition):
            return False
        return True

    def get(self, record_id: str) -> R | None:
        snapshot = self._ref().document(record_id).get()
        return self.record_type.model_validate(snapshot.to_dict()) if snapshot.exists else None

    def recent(self, limit: int) -> list[R]:
        query = self._ref().order_by(self.date_field, direction=fs.Query.DESCENDING).limit(limit)
        records = [self.record_type.model_validate(doc.to_dict()) for doc in query.stream()]
        return sorted(records, key=lambda r: (getattr(r, self.date_field), r.created_at), reverse=True)

    def delete(self, record_id: str) -> bool:
        document = self._ref().document(record_id)
        if not document.get().exists:
            return False
        document.delete()
        return True


def get_store() -> DatedStore[Workout]:
    return DatedStore(WORKOUTS, Workout, "performed_on")


def get_meal_store() -> DatedStore[Meal]:
    return DatedStore(MEALS, Meal, "eaten_on")


def get_checkin_store() -> DatedStore[CheckIn]:
    return DatedStore(CHECKINS, CheckIn, "checked_on")


class TargetsStore:
    def _ref(self):
        return firestore.client().collection(SETTINGS).document("targets")

    def get(self) -> Targets:
        snapshot = self._ref().get()
        return Targets.model_validate(snapshot.to_dict()) if snapshot.exists else Targets()

    def set(self, targets: Targets) -> None:
        self._ref().set(targets.model_dump(mode="json"))


def get_targets_store() -> TargetsStore:
    return TargetsStore()


class TrainingStore:
    def _ref(self):
        return firestore.client().collection(SETTINGS).document("training")

    def get(self) -> TrainingProfile:
        return TrainingProfile.model_validate(self._ref().get().to_dict() or {})

    def set(self, profile: TrainingProfile) -> None:
        self._ref().set(profile.model_dump(mode="json"))


def get_training_store() -> TrainingStore:
    return TrainingStore()


def get_recovery_store() -> DatedStore[Reading]:
    return DatedStore("body_recovery", Reading, "day")
