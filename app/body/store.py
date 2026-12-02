"""Firestore storage for workouts. The Body module owns the `body_*` collections;
no other module reads or writes them."""

from google.cloud import firestore

from app.body.workouts import Workout

WORKOUTS = "body_workouts"

_client: firestore.Client | None = None


def _workouts() -> firestore.CollectionReference:
    global _client
    if _client is None:
        _client = firestore.Client()  # project and credentials from the Cloud Run environment
    return _client.collection(WORKOUTS)


class WorkoutStore:
    def add(self, workout: Workout) -> None:
        _workouts().document(workout.id).set(workout.model_dump(mode="json"))

    def recent(self, limit: int) -> list[Workout]:
        """Newest first by date (ties by creation time)."""
        query = _workouts().order_by("performed_on", direction=firestore.Query.DESCENDING).limit(limit)
        workouts = [Workout.model_validate(doc.to_dict()) for doc in query.stream()]
        return sorted(workouts, key=lambda w: (w.performed_on, w.created_at), reverse=True)

    def delete(self, workout_id: str) -> bool:
        document = _workouts().document(workout_id)
        if not document.get().exists:
            return False
        document.delete()
        return True


def get_store() -> WorkoutStore:
    return WorkoutStore()
