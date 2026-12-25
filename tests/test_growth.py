import json
from datetime import UTC, date, datetime, timedelta

import pytest

from app.growth import goals as growth
from app.growth.goals import Goal, Milestone, PlannedPriority, Suggestions, WeekPlan
from app.growth.recommendations import propose
from app.growth.store import get_goal_store, get_week_store
from app.platform import model
from tests.conftest import AUTH


class MemoryGoals:
    def __init__(self):
        self.goals = {}

    def all(self):
        return list(self.goals.values())

    def get(self, goal_id):
        return self.goals.get(goal_id)

    def put(self, goal):
        self.goals[goal.id] = goal

    def delete(self, goal_id):
        self.goals.pop(goal_id, None)


class MemoryWeeks:
    def __init__(self):
        self.plans = {}

    def get(self, week_start):
        return self.plans.get(week_start)

    def put(self, plan):
        self.plans[plan.week_start] = plan


@pytest.fixture
def stores(client):
    goals, weeks = MemoryGoals(), MemoryWeeks()
    client.app.dependency_overrides[get_goal_store] = lambda: goals
    client.app.dependency_overrides[get_week_store] = lambda: weeks
    yield goals, weeks
    client.app.dependency_overrides.clear()


def create(client, title="Crack backend interviews", milestones=("Arrays", "Graphs", "System design")):
    return client.post("/v1/growth/goals", headers=AUTH, json={"title": title, "kind": "career", "milestones": list(milestones)}).json()


class TestGoals:
    def test_create_with_milestones_in_order(self, client, stores):
        goal = create(client, milestones=("Arrays", " ", "Graphs"))
        assert goal["domain"] == "growth" and goal["status"] == "active"
        assert [m["title"] for m in goal["milestones"]] == ["Arrays", "Graphs"]

    def test_list_active_first(self, client, stores):
        old = create(client, title="Old")
        create(client, title="New")
        client.patch(f"/v1/growth/goals/{old['id']}", headers=AUTH, json={"status": "done"})
        assert [g["title"] for g in client.get("/v1/growth/goals", headers=AUTH).json()] == ["New", "Old"]

    def test_milestone_done_undone_and_due_date(self, client, stores):
        goal = create(client)
        mid = goal["milestones"][0]["id"]
        url = f"/v1/growth/goals/{goal['id']}/milestones/{mid}"

        done = client.patch(url, headers=AUTH, json={"done": True}).json()["milestones"][0]
        assert done["done_at"] is not None
        again = client.patch(url, headers=AUTH, json={"done": True}).json()["milestones"][0]
        assert again["done_at"] == done["done_at"]  # ticking twice keeps the first time
        assert client.patch(url, headers=AUTH, json={"done": False}).json()["milestones"][0]["done_at"] is None

        assert client.patch(url, headers=AUTH, json={"due_on": "2026-12-10"}).json()["milestones"][0]["due_on"] == "2026-12-10"
        assert client.patch(url, headers=AUTH, json={"title": "Arrays and strings"}).json()["milestones"][0]["due_on"] == "2026-12-10"
        assert client.patch(url, headers=AUTH, json={"due_on": None}).json()["milestones"][0]["due_on"] is None

    def test_add_accepted_suggestions_records_the_model(self, client, stores):
        goal = create(client, milestones=())
        body = {"milestones": [{"title": "Build a URL shortener"}], "model": "test-model"}
        added = client.post(f"/v1/growth/goals/{goal['id']}/milestones", headers=AUTH, json=body).json()["milestones"]
        assert [(m["title"], m["model"]) for m in added] == [("Build a URL shortener", "test-model")]

    def test_delete_milestone_and_goal(self, client, stores):
        goal = create(client)
        mid = goal["milestones"][0]["id"]
        left = client.delete(f"/v1/growth/goals/{goal['id']}/milestones/{mid}", headers=AUTH).json()["milestones"]
        assert len(left) == 2
        assert client.delete(f"/v1/growth/goals/{goal['id']}/milestones/{mid}", headers=AUTH).status_code == 404
        assert client.delete(f"/v1/growth/goals/{goal['id']}", headers=AUTH).status_code == 204
        assert client.get("/v1/growth/goals", headers=AUTH).json() == []

    def test_validation_and_access(self, client, stores):
        assert client.post("/v1/growth/goals", headers=AUTH, json={"title": "", "kind": "career"}).status_code == 422
        assert client.post("/v1/growth/goals", headers=AUTH, json={"title": "x", "kind": "hobby"}).status_code == 422
        assert client.patch(f"/v1/growth/goals/{'0' * 32}", headers=AUTH, json={"title": "x"}).status_code == 404
        assert client.get("/v1/growth/goals").status_code == 401


class TestSuggestions:
    def test_sends_only_titles_and_saves_nothing(self, client, stores, monkeypatch):
        goal = create(client, milestones=("Arrays", "Graphs"))
        client.patch(f"/v1/growth/goals/{goal['id']}/milestones/{goal['milestones'][0]['id']}", headers=AUTH, json={"done": True})
        sent = []

        def call_model(task, system, prompt, schema):
            sent.append((task, json.loads(prompt)))
            titles = ["Dynamic programming", "Mock interview", "Resume", "Extra"]
            return Suggestions(milestones=[{"title": t} for t in titles]), "test-model"

        monkeypatch.setattr(model, "call_model", call_model)
        draft = client.post(f"/v1/growth/goals/{goal['id']}/suggest", headers=AUTH).json()

        assert draft == {"milestones": ["Dynamic programming", "Mock interview", "Resume"], "model": "test-model"}
        expected = {"goal": "Crack backend interviews", "kind": "career", "done": ["Arrays"], "open": ["Graphs"]}
        assert sent == [("growth.next_steps", expected)]
        assert len(stores[0].all()[0].milestones) == 2

    def test_limit_reached(self, client, stores, monkeypatch):
        goal = create(client)

        def limited(*args):
            raise model.ModelUnavailable("limit_reached")

        monkeypatch.setattr(model, "call_model", limited)
        assert client.post(f"/v1/growth/goals/{goal['id']}/suggest", headers=AUTH).status_code == 429


class TestWeeks:
    MONDAY = "2026-11-30"

    def test_pick_priorities_and_see_progress(self, client, stores):
        goal = create(client)
        a, b, _ = goal["milestones"]
        refs = [{"goal_id": goal["id"], "milestone_id": m["id"]} for m in (a, b)]
        week = client.put(f"/v1/growth/weeks/{self.MONDAY}/priorities", headers=AUTH, json={"priorities": refs}).json()
        assert [(p["title"], p["done"]) for p in week["priorities"]] == [("Arrays", False), ("Graphs", False)]

        client.patch(f"/v1/growth/goals/{goal['id']}/milestones/{a['id']}", headers=AUTH, json={"done": True})
        week = client.get(f"/v1/growth/weeks/{self.MONDAY}", headers=AUTH).json()
        assert [p["done"] for p in week["priorities"]] == [True, False]
        assert week["week_end"] == "2026-12-06"

    def test_rules(self, client, stores):
        goal = create(client)
        ref = {"goal_id": goal["id"], "milestone_id": goal["milestones"][0]["id"]}
        put = lambda week, refs: client.put(f"/v1/growth/weeks/{week}/priorities", headers=AUTH, json={"priorities": refs})  # noqa: E731
        assert put("2026-12-01", [ref]).status_code == 422  # a Tuesday
        assert put(self.MONDAY, [ref, ref]).status_code == 422  # picked twice
        assert put(self.MONDAY, [{"goal_id": goal["id"], "milestone_id": "x" * 32}]).status_code == 422
        assert put(self.MONDAY, [ref] * 4).status_code == 422  # more than 3
        assert put(self.MONDAY, []).status_code == 200  # clearing is allowed

    def test_completed_this_week_uses_local_dates(self):
        monday = date(2026, 11, 30)
        late_sunday = datetime(2026, 12, 6, 18, 45, tzinfo=UTC)  # 00:15 Monday in India: next week
        goal = goal_with([("Inside", datetime(2026, 12, 6, 10, tzinfo=UTC), None), ("Next week", late_sunday, None)])
        view = growth.week_view(monday, None, [goal])
        assert [c.title for c in view.completed] == ["Inside"]


# --- Rules ---

TODAY = date(2026, 12, 2)  # a Wednesday
NOW = datetime(2026, 12, 2, 9, tzinfo=UTC)


def goal_with(milestones, created=datetime(2026, 11, 1, tzinfo=UTC), status="active", title="Goal", gid="g" * 32):
    return Goal(
        id=gid, domain="growth", owner="me", schema_version=1, provenance="user_entered", created_at=created,
        title=title, kind="career", status=status,
        milestones=[
            Milestone(id=f"{i:032x}", title=t, done_at=done, due_on=due, created_at=created)
            for i, (t, done, due) in enumerate(milestones)
        ],
    )


def plan(week_start, goal, indexes):
    return WeekPlan(
        id=week_start.isoformat(), domain="growth", owner="me", schema_version=1, provenance="user_entered", created_at=NOW,
        week_start=week_start,
        priorities=[
            PlannedPriority(goal_id=goal.id, milestone_id=goal.milestones[i].id, goal_title=goal.title, title=goal.milestones[i].title)
            for i in indexes
        ],
    )


def titles(recommendations):
    return [r.title for r in recommendations]


class TestRules:
    def test_pick_priorities_with_carry_over(self):
        recent = datetime(2026, 11, 28, tzinfo=UTC)
        goal = goal_with([("Arrays", recent, None), ("Graphs", None, None), ("DP", None, None)])
        last_week = plan(date(2026, 11, 23), goal, [0, 1])
        (pick,) = propose([goal], None, last_week, TODAY, NOW)
        assert pick.title == "Pick this week's priorities"
        assert "Unfinished from last week: Graphs" in pick.summary
        assert pick.rationale == "Last week you finished 1 of 2 priorities."

    def test_no_nudge_once_picked_or_with_nothing_open(self):
        recent = datetime(2026, 11, 28, tzinfo=UTC)
        goal = goal_with([("Arrays", recent, None), ("Graphs", None, None)])
        assert propose([goal], plan(date(2026, 11, 30), goal, [1]), None, TODAY, NOW) == []
        finished = goal_with([("Arrays", recent, None)])
        assert titles(propose([finished], None, None, TODAY, NOW)) == []

    def test_overdue_milestone(self):
        recent = datetime(2026, 11, 28, tzinfo=UTC)
        goal = goal_with([("Arrays", recent, None), ("Graphs", None, date(2026, 12, 1)), ("DP", None, date(2026, 12, 2))])
        this_week = plan(date(2026, 11, 30), goal, [1])
        assert titles(propose([goal], this_week, None, TODAY, NOW)) == ["Overdue: Graphs"]

    def test_stalled_goal_names_the_next_milestone(self):
        goal = goal_with([("Arrays", datetime(2026, 11, 10, tzinfo=UTC), None), ("Graphs", None, None)])
        this_week = plan(date(2026, 11, 30), goal, [1])
        (stalled,) = propose([goal], this_week, None, TODAY, NOW)
        assert stalled.title == "Goal: no progress for 22 days"
        assert stalled.summary == "Next milestone: Graphs."

    def test_new_and_inactive_goals_are_not_stalled(self):
        fresh = goal_with([("Arrays", None, None)], created=datetime(2026, 11, 25, tzinfo=UTC))
        done = goal_with([("Arrays", None, None)], status="done")
        weeks = plan(date(2026, 11, 30), fresh, [0])
        assert propose([fresh, done], weeks, None, TODAY, NOW) == []

    def test_stalled_key_holds_until_progress(self):
        goal = goal_with([("Arrays", datetime(2026, 11, 10, tzinfo=UTC), None), ("Graphs", None, None)])
        this_week = plan(date(2026, 11, 30), goal, [1])
        first = propose([goal], this_week, None, TODAY, NOW)[0].id
        assert propose([goal], this_week, None, TODAY + timedelta(days=1), NOW)[0].id == first


def test_focus_session(client, stores):
    goal = create(client)
    url = f"/v1/growth/goals/{goal['id']}/sessions"
    body = dict(day="2026-12-01", minutes=25, note="Solved two questions", milestone_id=goal["milestones"][0]["id"])
    assert client.post(url, json=body).status_code == 401
    assert client.post(url, headers=AUTH, json={**body, "minutes": 0}).status_code == 422
    assert client.post(url, headers=AUTH, json={**body, "milestone_id": "unknown"}).status_code == 422
    assert client.post(url, headers=AUTH, json=body).json()["sessions"] == [body]
