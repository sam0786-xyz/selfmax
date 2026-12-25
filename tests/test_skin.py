from datetime import UTC, date, datetime

import pytest

from app.skin import routes
from app.skin.recommendations import propose
from app.skin.routines import LoggedProduct, RoutineLog, Routines, Step, streak
from app.skin.store import get_skin_store
from tests.conftest import AUTH

TODAY = date(2026, 12, 2)  # a Wednesday (weekday 2)


class MemorySkin:
    def __init__(self):
        self.product_docs, self.routine_doc, self.log_docs, self.observation_docs = {}, Routines(), {}, {}
        self.explanation_docs = {}

    def products(self):
        return list(self.product_docs.values())

    def put_product(self, product):
        self.product_docs[product.id] = product

    def delete_product(self, product_id):
        self.product_docs.pop(product_id, None)

    def routines(self):
        return self.routine_doc

    def put_routines(self, routines):
        self.routine_doc = routines

    def logs_since(self, since):
        return [log for log in self.log_docs.values() if log.logged_on >= since]

    def put_log(self, log):
        self.log_docs[log.id] = log

    def delete_log(self, log_id):
        return self.log_docs.pop(log_id, None) is not None

    def observations_since(self, since):
        return [o for o in self.observation_docs.values() if o.observed_on >= since]

    def put_observation(self, observation):
        self.observation_docs[observation.id] = observation

    def delete_observation(self, observation_id):
        return self.observation_docs.pop(observation_id, None) is not None

    def explanations(self):
        return {e.key: e for e in self.explanation_docs.values()}

    def put_explanation(self, explanation):
        self.explanation_docs[explanation.id] = explanation


@pytest.fixture
def store(client, monkeypatch):
    memory = MemorySkin()
    monkeypatch.setattr(routes, "_today", lambda: TODAY)
    client.app.dependency_overrides[get_skin_store] = lambda: memory
    yield memory
    client.app.dependency_overrides.clear()


def product(client, name, **extra):
    return client.post("/v1/skin/products", headers=AUTH, json={"name": name, **extra}).json()["id"]


def set_routines(client, morning=(), evening=()):
    body = {"morning": [s if isinstance(s, dict) else {"product_id": s} for s in morning],
            "evening": [s if isinstance(s, dict) else {"product_id": s} for s in evening]}
    return client.put("/v1/skin/routines", headers=AUTH, json=body)


def log(client, routine, used, skipped=(), day=TODAY):
    return client.put(f"/v1/skin/logs/{day}/{routine}", headers=AUTH, json={"used": list(used), "skipped": list(skipped)})


def today(client):
    return client.get("/v1/skin/today", headers=AUTH).json()


class TestProducts:
    def test_create_cleans_fields(self, client, store):
        sent = {"name": " Retinol serum ", "brand": "  ", "ingredients": [" Retinol 0.3% ", ""]}
        created = client.post("/v1/skin/products", headers=AUTH, json=sent)
        body = created.json()
        assert (body["name"], body["brand"], body["ingredients"], body["domain"]) == ("Retinol serum", None, ["Retinol 0.3%"], "skin")

    def test_patch_only_sent_fields(self, client, store):
        pid = product(client, "Cleanser", brand="CeraVe")
        renamed = client.patch(f"/v1/skin/products/{pid}", headers=AUTH, json={"name": "Foaming cleanser"}).json()
        assert (renamed["name"], renamed["brand"]) == ("Foaming cleanser", "CeraVe")
        assert client.patch(f"/v1/skin/products/{pid}", headers=AUTH, json={"brand": None}).json()["brand"] is None
        assert client.patch(f"/v1/skin/products/{pid}", headers=AUTH, json={"status": "retired"}).json()["status"] == "retired"

    def test_delete_removes_it_from_routines_but_not_history(self, client, store):
        keep, gone = product(client, "Moisturiser"), product(client, "Toner")
        set_routines(client, morning=[gone, keep], evening=[gone])
        log(client, "morning", [gone, keep])
        assert client.delete(f"/v1/skin/products/{gone}", headers=AUTH).status_code == 204
        assert client.get("/v1/skin/routines", headers=AUTH).json() == {"morning": [{"product_id": keep, "days": []}], "evening": []}
        assert [p["name"] for p in today(client)["morning"]["log"]["used"]] == ["Toner", "Moisturiser"]

    def test_usage(self, client, store):
        pid = product(client, "Sunscreen")
        log(client, "morning", [pid], day=date(2026, 11, 30))
        log(client, "morning", [pid])
        (view,) = client.get("/v1/skin/products", headers=AUTH).json()
        assert (view["last_used_on"], view["uses_30d"]) == ("2026-12-02", 2)

    def test_validation_and_access(self, client, store):
        assert client.post("/v1/skin/products", headers=AUTH, json={"name": ""}).status_code == 422
        assert client.post("/v1/skin/products", headers=AUTH, json={"name": "x", "ingredients": ["y" * 61]}).status_code == 422
        assert client.patch(f"/v1/skin/products/{'0' * 32}", headers=AUTH, json={"name": "x"}).status_code == 404
        assert client.get("/v1/skin/products").status_code == 401


class TestRoutines:
    def test_steps_due_today_in_order(self, client, store):
        cleanser, retinol, vitc, spf = (product(client, n) for n in ("Cleanser", "Retinol", "Vitamin C", "SPF"))
        client.patch(f"/v1/skin/products/{vitc}", headers=AUTH, json={"status": "retired"})
        assert set_routines(
            client,
            morning=[cleanser, vitc, spf],
            evening=[cleanser, {"product_id": retinol, "days": [0, 2, 4]}, {"product_id": spf, "days": [1, 3]}],
        ).status_code == 200
        day = today(client)
        assert [s["name"] for s in day["morning"]["due"]] == ["Cleanser", "SPF"]  # retired products drop out
        assert [s["name"] for s in day["evening"]["due"]] == ["Cleanser", "Retinol"]  # Wednesday

    def test_validation(self, client, store):
        pid = product(client, "Cleanser")
        assert set_routines(client, morning=[pid, pid]).status_code == 422
        assert set_routines(client, morning=["f" * 32]).status_code == 422
        assert set_routines(client, morning=[{"product_id": pid, "days": [7]}]).status_code == 422
        every_day = set_routines(client, morning=[{"product_id": pid, "days": [0, 1, 2, 3, 4, 5, 6]}]).json()
        assert every_day["morning"][0]["days"] == []


class TestLogs:
    def test_log_replace_and_undo(self, client, store):
        a, b = product(client, "Cleanser"), product(client, "Retinol")
        first = log(client, "evening", [a, b]).json()
        assert first["id"] == "2026-12-02-evening"
        log(client, "evening", [a], skipped=[b])  # logging again replaces
        assert len(store.log_docs) == 1
        day = today(client)["evening"]
        assert [p["name"] for p in day["log"]["skipped"]] == ["Retinol"]
        assert day["streak"] == 1
        assert day["last_7"] == [False] * 6 + [True]  # oldest first, today last

        assert client.delete("/v1/skin/logs/2026-12-02/evening", headers=AUTH).status_code == 204
        assert today(client)["evening"]["log"] is None
        assert client.delete("/v1/skin/logs/2026-12-02/evening", headers=AUTH).status_code == 404

    def test_rules(self, client, store):
        a = product(client, "Cleanser")
        assert log(client, "morning", []).status_code == 422  # nothing used
        assert log(client, "morning", [a], skipped=[a]).status_code == 422
        assert log(client, "morning", ["f" * 32]).status_code == 422
        assert log(client, "morning", [a], day=date(2026, 12, 3)).status_code == 422  # future
        assert log(client, "morning", [a], day=date(2026, 11, 24)).status_code == 422  # more than 7 days back
        assert log(client, "morning", [a], day=date(2026, 11, 25)).status_code == 200
        assert log(client, "noon", [a]).status_code == 422

    def test_an_earlier_day_can_be_viewed_and_logged(self, client, store):
        cleanser, retinol = product(client, "Cleanser"), product(client, "Retinol")
        set_routines(client, evening=[cleanser, {"product_id": retinol, "days": [0]}])  # retinol on Mondays
        monday = client.get("/v1/skin/today?on=2026-11-30", headers=AUTH).json()
        assert monday["date"] == "2026-11-30"
        assert [s["name"] for s in monday["evening"]["due"]] == ["Cleanser", "Retinol"]  # that day's steps
        assert monday["evening"]["log"] is None

        assert log(client, "evening", [cleanser, retinol], day=date(2026, 11, 30)).status_code == 200
        assert client.get("/v1/skin/today?on=2026-11-30", headers=AUTH).json()["evening"]["log"] is not None
        assert today(client)["evening"]["log"] is None  # today is untouched
        assert today(client)["evening"]["last_7"] == [False, False, False, False, True, False, False]

    def test_earlier_day_outside_the_window_is_422(self, client, store):
        assert client.get("/v1/skin/today?on=2026-11-24", headers=AUTH).status_code == 422
        assert client.get("/v1/skin/today?on=2026-12-03", headers=AUTH).status_code == 422


def test_streak():
    logged = {date(2026, 12, d) for d in (1, 2)} | {date(2026, 11, 29)}
    assert streak(logged, TODAY) == 2
    assert streak(logged - {TODAY}, TODAY) == 1  # today not logged yet: counts to yesterday
    assert streak(set(), TODAY) == 0


def make_log(day, routine="evening"):
    return RoutineLog(
        id=f"{day}-{routine}", domain="skin", owner="me", schema_version=1, provenance="user_entered",
        created_at=datetime(2026, 12, 1, tzinfo=UTC), logged_on=day, routine=routine,
        used=[LoggedProduct(product_id="p", name="Cleanser")], skipped=[],
    )


class TestRule:
    NOW = datetime(2026, 12, 2, 9, tzinfo=UTC)
    ROUTINES = Routines(evening=[Step(product_id="p")])

    def test_routine_gap(self):
        (gap,) = propose(self.ROUTINES, [make_log(date(2026, 11, 28)), make_log(date(2026, 11, 29))], TODAY, self.NOW)
        assert gap.title == "Evening routine: not logged for 3 days"

    def test_quiet_when_recent_unset_or_never_logged(self):
        assert propose(self.ROUTINES, [make_log(date(2026, 11, 30))], TODAY, self.NOW) == []
        assert propose(Routines(), [make_log(date(2026, 11, 1))], TODAY, self.NOW) == []
        assert propose(self.ROUTINES, [], TODAY, self.NOW) == []


def test_weekday_only_reminders_wait_for_scheduled_days():
    routines = Routines(evening=[Step(product_id="p", days=[0])])
    last = make_log(date(2026, 11, 23))
    assert propose(routines, [last], TODAY, datetime(2026, 12, 2, tzinfo=UTC)) == []
