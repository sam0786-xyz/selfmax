import json

import pytest

from app.platform import model
from app.skin.conflicts import Active, Findings, actives, find
from app.skin.recommendations import propose_conflicts
from app.skin.routines import Routines
from tests import test_skin
from tests.conftest import AUTH
from tests.test_skin import product, set_routines
from tests.test_skin_observations import NOW, make_product

store = test_skin.store  # the in-memory Skin store fixture


def named(pid, name, *ingredients, status="active"):
    return make_product(pid, name).model_copy(update={"ingredients": list(ingredients), "status": status})


def routines(morning=(), evening=()):
    def steps(items):
        return [{"product_id": i, "days": []} if isinstance(i, str) else {"product_id": i[0], "days": i[1]} for i in items]

    return Routines.model_validate({"morning": steps(morning), "evening": steps(evening)})


@pytest.mark.parametrize(
    ("name", "ingredients", "expected"),
    [
        ("Retinol 0.3% serum", [], {Active.RETINOID}),
        ("Night cream", ["Adapalene 0.1%"], {Active.RETINOID}),
        ("AHA/BHA toner", [], {Active.AHA, Active.BHA}),
        ("Exfoliating toner", ["glycolic acid 7%"], {Active.AHA}),
        ("Spot gel", ["Benzoyl peroxide 2.5%"], {Active.BENZOYL_PEROXIDE}),
        ("Vitamin C serum", ["ferulic acid"], {Active.VITAMIN_C}),
        ("Ahava mud mask", [], set()),  # "aha" only as a whole word
        ("Gentle cleanser", ["ceramides", "niacinamide"], set()),
    ],
)
def test_actives(name, ingredients, expected):
    assert actives(named("p", name, *ingredients)) == expected


class TestFind:
    def test_same_routine_on_shared_days(self):
        products = [named("toner", "Glycolic toner"), named("ret", "Retinol serum")]
        (conflict,) = find(routines(evening=["toner", ("ret", [0, 2, 4])]), products)
        assert (conflict.rule, conflict.routine, conflict.days) == ("retinoid_aha", "evening", [0, 2, 4])
        assert (conflict.product_ids, conflict.products) == (["ret", "toner"], ["Retinol serum", "Glycolic toner"])
        assert conflict.evidence == "moderate"

    def test_every_day_when_both_are(self):
        products = [named("c", "Vitamin C serum"), named("bpo", "Spot gel", "benzoyl peroxide")]
        (conflict,) = find(routines(morning=["c", "bpo"]), products)
        assert (conflict.rule, conflict.days, conflict.evidence) == ("vitamin_c_bpo", [], "limited")

    def test_no_conflict_across_routines_disjoint_days_or_within_one_product(self):
        products = [named("c", "Vitamin C serum"), named("aha", "Lactic acid serum"), named("both", "AHA/BHA toner")]
        assert find(routines(morning=["c"], evening=["aha"]), products) == []
        assert find(routines(evening=[("c", [0, 2]), ("aha", [1, 3])]), products) == []
        assert find(routines(evening=["both"]), products) == []

    def test_retired_products_are_ignored(self):
        products = [named("ret", "Retinol"), named("aha", "Glycolic toner", status="retired")]
        assert find(routines(evening=["ret", "aha"]), products) == []

    def test_one_pair_can_match_several_rules(self):
        products = [named("ret", "Tretinoin cream"), named("both", "AHA/BHA toner")]
        assert [c.rule for c in find(routines(evening=["ret", "both"]), products)] == ["retinoid_aha", "retinoid_bha"]


def test_recommendation():
    products = [named("toner", "Glycolic toner"), named("ret", "Retinol serum")]
    (rec,) = propose_conflicts(find(routines(evening=["toner", ("ret", [0, 2, 4])]), products), NOW)
    assert rec.title == "Possible conflict: Retinol serum + Glycolic toner"
    assert rec.summary.startswith("Retinoid with an AHA in your evening routine, Mon, Wed, Fri.")
    assert "not a diagnosis" in rec.rationale and "Evidence: moderate" in rec.rationale


class TestRoutes:
    def test_conflicts(self, client, store):
        ret = product(client, "Retinol 0.3%")
        toner = product(client, "Toner", ingredients=["salicylic acid"])
        set_routines(client, evening=[ret, toner])
        (conflict,) = client.get("/v1/skin/conflicts", headers=AUTH).json()
        assert (conflict["rule"], conflict["products"]) == ("retinoid_bha", ["Retinol 0.3%", "Toner"])

    def test_check_sends_names_and_found_conflicts_and_drops_unknown_products(self, client, store, monkeypatch):
        ret = product(client, "Retinol 0.3%", brand="The Ordinary")
        toner = product(client, "Toner", ingredients=["salicylic acid"])
        mask = product(client, "Clay mask", ingredients=["sulfur"])
        set_routines(client, evening=[ret, toner, {"product_id": mask, "days": [5]}])
        sent = []

        def call_model(task, system, prompt, schema):
            sent.append((task, prompt))
            return Findings(findings=[
                {"products": ["Retinol 0.3%", "Clay mask"], "issue": "Sulfur is drying.", "suggestion": "Skip retinol on mask nights.",
                 "evidence": "limited"},
                {"products": ["Mystery serum"], "issue": "Made up.", "suggestion": "Ignore.", "evidence": "limited"},
            ]), "test-model"

        monkeypatch.setattr(model, "call_model", call_model)
        draft = client.post("/v1/skin/routines/check", headers=AUTH).json()

        assert [f["products"] for f in draft["findings"]] == [["Retinol 0.3%", "Clay mask"]]
        assert draft["model"] == "test-model"
        ((task, prompt),) = sent
        assert task == "skin.routine_check"
        assert ret not in prompt and "The Ordinary" not in prompt
        data = json.loads(prompt)
        assert [s["product"] for s in data["routines"]["evening"]] == ["Retinol 0.3%", "Toner", "Clay mask"]
        assert data["already_found"] == [
            {"routine": "evening", "products": ["Retinol 0.3%", "Toner"], "issue": "Retinoid with a BHA", "days": "every day"}
        ]

    def test_check_needs_a_routine_and_a_model(self, client, store, monkeypatch):
        assert client.post("/v1/skin/routines/check", headers=AUTH).status_code == 422
        set_routines(client, morning=[product(client, "Cleanser")])
        for reason, status in (("limit_reached", 429), ("failed", 503)):
            def unavailable(*args, reason=reason):
                raise model.ModelUnavailable(reason)

            monkeypatch.setattr(model, "call_model", unavailable)
            assert client.post("/v1/skin/routines/check", headers=AUTH).status_code == status
