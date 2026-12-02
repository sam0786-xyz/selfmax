import json
from datetime import UTC, datetime, timedelta

from app.platform import model
from app.platform.schemas import Priority
from app.skin.observations import Observation, Summary, progress
from app.skin.recommendations import propose_checkins
from app.skin.routines import LoggedProduct, Product, RoutineLog
from tests import test_skin
from tests.conftest import AUTH
from tests.test_skin import TODAY, product, set_routines

store = test_skin.store  # the in-memory Skin store fixture

NOW = datetime(2026, 12, 2, 12, tzinfo=UTC)


def check_in(client, day=TODAY, **fields):
    return client.put(f"/v1/skin/observations/{day}", headers=AUTH, json={"overall": 3, **fields})


def make_obs(day, overall=3, concerns=(), reaction=False, suspects=()):
    return Observation(
        id=day.isoformat(), domain="skin", owner="me", schema_version=1, provenance="user_entered", created_at=NOW,
        observed_on=day, overall=overall, concerns=[{"concern": c, "level": lvl} for c, lvl in concerns], note=None,
        photos_taken=False, reaction=reaction, suspects=[LoggedProduct(product_id=p, name=p.capitalize()) for p in suspects],
    )


def make_log(day, used=("cleanser",)):
    return RoutineLog(
        id=f"{day}-evening", domain="skin", owner="me", schema_version=1, provenance="user_entered", created_at=NOW,
        logged_on=day, routine="evening", used=[LoggedProduct(product_id=p, name=p) for p in used], skipped=[],
    )


def make_product(pid, name):
    return Product(id=pid, domain="skin", owner="me", schema_version=1, provenance="user_entered", created_at=NOW, name=name)


def days_ago(n):
    return TODAY - timedelta(days=n)


class TestCheckIns:
    def test_check_in_replace_and_delete(self, client, store):
        retinol = product(client, "Retinol")
        body = check_in(
            client, overall=2, concerns=[{"concern": "redness", "level": "moderate"}], note="  stinging after retinol ",
            photos_taken=True, reaction=True, suspects=[retinol, retinol],
        ).json()
        assert (body["id"], body["note"], body["photos_taken"]) == ("2026-12-02", "stinging after retinol", True)
        assert body["suspects"] == [{"product_id": retinol, "name": "Retinol"}]

        check_in(client, overall=4, note=" ")
        (only,) = client.get("/v1/skin/observations", headers=AUTH).json()
        assert (only["overall"], only["note"], only["reaction"], only["suspects"]) == (4, None, False, [])

        assert client.delete(f"/v1/skin/observations/{TODAY}", headers=AUTH).status_code == 204
        assert client.delete(f"/v1/skin/observations/{TODAY}", headers=AUTH).status_code == 404

    def test_history_newest_first(self, client, store):
        for n in (3, 0, 5):
            check_in(client, day=days_ago(n))
        dates = [o["observed_on"] for o in client.get("/v1/skin/observations", headers=AUTH).json()]
        assert dates == ["2026-12-02", "2026-11-29", "2026-11-27"]

    def test_validation(self, client, store):
        pid = product(client, "Cleanser")
        acne = {"concern": "acne", "level": "mild"}
        assert check_in(client, overall=0).status_code == 422
        assert check_in(client, overall=6).status_code == 422
        assert check_in(client, concerns=[acne, acne]).status_code == 422
        assert check_in(client, concerns=[{"concern": "wrinkles", "level": "mild"}]).status_code == 422
        assert check_in(client, suspects=[pid]).status_code == 422  # suspects need a reaction
        assert check_in(client, reaction=True, suspects=["f" * 32]).status_code == 422
        assert check_in(client, note="x" * 301).status_code == 422
        assert check_in(client, day=days_ago(8)).status_code == 422
        assert check_in(client, day=TODAY + timedelta(days=1)).status_code == 422
        assert check_in(client, day=days_ago(7)).status_code == 200
        assert client.put(f"/v1/skin/observations/{TODAY}", json={"overall": 3}).status_code == 401


class TestProgress:
    def test_last_four_weeks_against_the_four_before(self):
        before = [make_obs(days_ago(n), overall=2, concerns=[("acne", "moderate")]) for n in (30, 35, 40)]
        after = [make_obs(days_ago(n), overall=4, concerns=[("acne", "mild")]) for n in (1, 5, 9)]
        after.append(make_obs(days_ago(12), overall=4, concerns=[("acne", "mild"), ("dryness", "severe")]))
        (comparison,) = progress(before + after, [], [], TODAY)
        assert (comparison.title, comparison.before_checkins, comparison.after_checkins) == ("Last 4 weeks vs the 4 before", 3, 4)
        changes = {c.label: (c.before, c.after, c.direction) for c in comparison.changes}
        assert changes == {"Overall": (2.0, 4.0, "better"), "Acne": (2.0, 1.0, "better"), "Dryness": (0.0, 0.8, "worse")}

    def test_small_differences_read_as_the_same(self):
        observations = [make_obs(days_ago(n), overall=3) for n in (30, 31, 32)] + [make_obs(days_ago(n), overall=3) for n in (1, 2, 3)]
        observations[-1] = make_obs(days_ago(3), overall=4)  # 3.0 -> 3.3
        (comparison,) = progress(observations, [], [], TODAY)
        assert [(c.label, c.direction) for c in comparison.changes] == [("Overall", "same")]

    def test_needs_three_check_ins_each_side(self):
        observations = [make_obs(days_ago(n)) for n in (30, 31, 1, 2, 3)]
        assert progress(observations, [], [], TODAY) == []

    def test_since_starting_a_product(self):
        started = days_ago(20)
        logs = [make_log(started - timedelta(days=n)) for n in (1, 3, 5)]  # tracked without retinol first
        logs += [make_log(started + timedelta(days=n), used=("cleanser", "retinol")) for n in (0, 2, 4)]
        observations = [make_obs(started - timedelta(days=n), overall=2) for n in (2, 4, 6)]
        observations += [make_obs(started + timedelta(days=n), overall=4) for n in (3, 8, 15)]
        products = [make_product("retinol", "Retinol"), make_product("cleanser", "Cleanser")]

        titles = [c.title for c in progress(observations, logs, products, TODAY)]
        assert titles == ["Since starting Retinol on 12 Nov"]  # cleanser was in use since tracking began

    def test_no_product_comparison_without_tracking_before_it(self):
        started = days_ago(20)
        logs = [make_log(started + timedelta(days=n), used=("retinol",)) for n in (0, 2, 4)]
        observations = [make_obs(started - timedelta(days=n)) for n in (2, 4, 6)]
        observations += [make_obs(started + timedelta(days=n)) for n in (3, 8, 15)]
        assert progress(observations, logs, [make_product("retinol", "Retinol")], TODAY) == []

    def test_route(self, client, store):
        for n in (0, 1, 2):
            check_in(client, day=days_ago(n), overall=4)
        assert client.get("/v1/skin/progress", headers=AUTH).json() == []
        # Check-ins older than the backfill window can only be seeded.
        store.observation_docs.update({o.id: o for o in (make_obs(days_ago(n), overall=2) for n in (30, 31, 32))})
        (comparison,) = client.get("/v1/skin/progress", headers=AUTH).json()
        assert comparison["changes"] == [{"label": "Overall", "before": 2.0, "after": 4.0, "direction": "better"}]


class TestSummary:
    def test_sends_checkins_and_routines_without_ids_or_brands(self, client, store, monkeypatch):
        retinol = product(client, "Retinol", brand="The Ordinary", ingredients=["retinol 0.5%"])
        set_routines(client, evening=[{"product_id": retinol, "days": [0, 2, 4]}])
        check_in(client, day=days_ago(2), overall=3, concerns=[{"concern": "acne", "level": "mild"}])
        check_in(client, day=days_ago(1), overall=4, photos_taken=True)
        check_in(client, overall=2, note="stinging", reaction=True, suspects=[retinol])
        sent = []

        def call_model(task, system, prompt, schema):
            sent.append((task, prompt))
            return Summary(patterns=["Stinging on the day you noted retinol."], ideas=["Consider fewer retinol nights."]), "test-model"

        monkeypatch.setattr(model, "call_model", call_model)
        draft = client.post("/v1/skin/summary", headers=AUTH).json()

        assert draft["patterns"] == ["Stinging on the day you noted retinol."]
        assert (draft["ideas"], draft["model"]) == (["Consider fewer retinol nights."], "test-model")
        ((task, prompt),) = sent
        assert task == "skin.summary"
        assert retinol not in prompt and "The Ordinary" not in prompt and "photos" not in prompt
        data = json.loads(prompt)
        assert data["checkins"][0] == {
            "date": "2026-12-02", "overall": 2, "concerns": {}, "note": "stinging", "reaction": True, "suspected": ["Retinol"],
        }
        assert data["checkins"][2]["concerns"] == {"acne": "mild"}
        evening = [{"product": "Retinol", "ingredients": ["retinol 0.5%"], "days": ["Mon", "Wed", "Fri"]}]
        assert data["routines"] == {"morning": [], "evening": evening}

    def test_needs_three_check_ins(self, client, store, monkeypatch):
        monkeypatch.setattr(model, "call_model", lambda *a: (_ for _ in ()).throw(AssertionError("no call")))
        check_in(client)
        assert client.post("/v1/skin/summary", headers=AUTH).status_code == 422

    def test_model_unavailable(self, client, store, monkeypatch):
        for n in (0, 1, 2):
            check_in(client, day=days_ago(n))
        for reason, status in (("limit_reached", 429), ("failed", 503)):
            def unavailable(*args, reason=reason):
                raise model.ModelUnavailable(reason)

            monkeypatch.setattr(model, "call_model", unavailable)
            assert client.post("/v1/skin/summary", headers=AUTH).status_code == status


class TestRules:
    def test_check_in_reminder(self):
        (rec,) = propose_checkins([make_obs(days_ago(9)), make_obs(days_ago(7))], TODAY, NOW)
        assert rec.title == "Skin check-in: last one 7 days ago"
        assert propose_checkins([make_obs(days_ago(6))], TODAY, NOW) == []
        assert propose_checkins([], TODAY, NOW) == []

    def test_repeated_reaction(self):
        observations = [
            make_obs(days_ago(20), reaction=True, suspects=["retinol", "acid"]),
            make_obs(days_ago(2), reaction=True, suspects=["retinol"]),
            make_obs(days_ago(1)),
        ]
        (rec,) = propose_checkins(observations, TODAY, NOW)
        assert (rec.title, rec.priority) == ("Possible reaction to Retinol", Priority.HIGH)
        assert "dermatologist" in rec.summary and "not a diagnosis" in rec.rationale
        assert len(rec.evidence) == 2

    def test_no_reaction_rule_for_one_or_old_reactions(self):
        observations = [make_obs(days_ago(n), reaction=True, suspects=["retinol"]) for n in (40, 1)]
        assert propose_checkins(observations, TODAY, NOW) == []
