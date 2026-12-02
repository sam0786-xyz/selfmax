"""Firestore storage for Growth. The Growth module owns the `growth_*`
collections; no other module reads or writes them."""

from app.growth.goals import Goal, WeekPlan
from app.platform import firestore

GOALS = "growth_goals"
WEEKS = "growth_weeks"


class GoalStore:
    def _ref(self):
        return firestore.client().collection(GOALS)

    def all(self) -> list[Goal]:
        return [Goal.model_validate(doc.to_dict()) for doc in self._ref().stream()]

    def get(self, goal_id: str) -> Goal | None:
        snapshot = self._ref().document(goal_id).get()
        return Goal.model_validate(snapshot.to_dict()) if snapshot.exists else None

    def put(self, goal: Goal) -> None:
        self._ref().document(goal.id).set(goal.model_dump(mode="json"))

    def delete(self, goal_id: str) -> None:
        self._ref().document(goal_id).delete()


class WeekStore:
    """One plan per week, keyed by the Monday it starts on."""

    def _ref(self):
        return firestore.client().collection(WEEKS)

    def get(self, week_start) -> WeekPlan | None:
        snapshot = self._ref().document(week_start.isoformat()).get()
        return WeekPlan.model_validate(snapshot.to_dict()) if snapshot.exists else None

    def put(self, plan: WeekPlan) -> None:
        self._ref().document(plan.week_start.isoformat()).set(plan.model_dump(mode="json"))


def get_goal_store() -> GoalStore:
    return GoalStore()


def get_week_store() -> WeekStore:
    return WeekStore()
