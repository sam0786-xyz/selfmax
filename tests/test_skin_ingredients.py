import pytest

from app.platform import model
from app.skin.ingredients import ModelExplanation, clean, from_guide
from tests import test_skin
from tests.conftest import AUTH
from tests.test_skin import product

store = test_skin.store  # the in-memory Skin store fixture

CENTELLA = ModelExplanation(
    recognised=True, group="Plant extract", what="Soothes the skin.", how_to_use="Morning or night.", cautions="Rarely irritating.",
    evidence="limited",
)


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("Retinol 0.3%", "Retinoids"),
        ("Glycolic acid 7%", "AHAs (alpha hydroxy acids)"),
        ("Zinc oxide 20%", "Sunscreen"),
        ("Sunscreen SPF 50", "Sunscreen"),
        ("Niacinamide 10%", "Niacinamide"),
        ("sodium hyaluronate", "Hyaluronic acid"),
        ("Centella asiatica extract", None),
        ("Ahava mud", None),
    ],
)
def test_guide(text, expected):
    found = from_guide(text)
    assert (found.name if found else None) == expected
    if found:
        assert found.source == "guide" and found.evidence in ("strong", "moderate", "limited")


def test_clean():
    assert clean(" Centella Asiatica Extract 1.5 % ") == "Centella Asiatica Extract"
    assert clean("Glycolic acid 7%,") == "Glycolic acid"


def explain(client, ingredient):
    return client.post("/v1/skin/ingredients/explain", headers=AUTH, json={"ingredient": ingredient})


class TestRoutes:
    def test_list(self, client, store):
        product(client, "Toner", ingredients=["Glycolic acid 7%", "Centella asiatica extract"])
        product(client, "Serum", ingredients=["glycolic acid 5%"])
        product(client, "Retinol serum")  # no ingredients listed: matched by name
        product(client, "Moisturiser")  # nothing to match
        old = product(client, "Old toner", ingredients=["Witch hazel"])
        client.patch(f"/v1/skin/products/{old}", headers=AUTH, json={"status": "retired"})

        items = client.get("/v1/skin/ingredients", headers=AUTH).json()
        summary = [(i["ingredient"], i["products"], i["explanation"] and i["explanation"]["name"]) for i in items]
        assert summary == [
            ("Centella asiatica extract", ["Toner"], None),
            ("glycolic acid", ["Serum", "Toner"], "AHAs (alpha hydroxy acids)"),  # as the first product writes it
            ("Retinol serum (from its name)", ["Retinol serum"], "Retinoids"),
        ]

    def test_explain_asks_gemini_once_with_only_the_name(self, client, store, monkeypatch):
        product(client, "Toner", ingredients=["Centella asiatica extract 1%"])
        sent = []

        def call_model(task, system, prompt, schema):
            sent.append((task, prompt))
            return CENTELLA, "test-model"

        monkeypatch.setattr(model, "call_model", call_model)
        first = explain(client, "centella asiatica extract").json()
        again = explain(client, "Centella Asiatica Extract 1%").json()

        assert sent == [("skin.ingredient_explain", "Centella asiatica extract")]  # as the product writes it, without the strength
        assert first == again
        assert (first["name"], first["source"], first["model"]) == ("Centella asiatica extract", "gemini", "test-model")
        (saved,) = store.explanation_docs.values()
        assert (saved.provenance, saved.key) == ("model_estimated", "centella asiatica extract")
        listed = client.get("/v1/skin/ingredients", headers=AUTH).json()
        assert listed[0]["explanation"]["what"] == "Soothes the skin."

    def test_guide_ingredients_need_no_model(self, client, store, monkeypatch):
        monkeypatch.setattr(model, "call_model", lambda *a: (_ for _ in ()).throw(AssertionError("no call")))
        product(client, "Serum", ingredients=["Niacinamide 10%"])
        assert explain(client, "Niacinamide 10%").json()["name"] == "Niacinamide"
        assert store.explanation_docs == {}

    def test_only_your_ingredients(self, client, store, monkeypatch):
        monkeypatch.setattr(model, "call_model", lambda *a: (_ for _ in ()).throw(AssertionError("no call")))
        product(client, "Toner", ingredients=["Centella"])
        assert explain(client, "Snail mucin").status_code == 404
        assert explain(client, "").status_code == 422

    def test_not_recognised_is_not_saved(self, client, store, monkeypatch):
        product(client, "Toner", ingredients=["Xyzzy"])
        monkeypatch.setattr(model, "call_model", lambda *a: (CENTELLA.model_copy(update={"recognised": False}), "test-model"))
        assert explain(client, "Xyzzy").status_code == 422
        assert store.explanation_docs == {}

    def test_model_unavailable(self, client, store, monkeypatch):
        product(client, "Toner", ingredients=["Centella"])
        for reason, status in (("limit_reached", 429), ("failed", 503)):
            def unavailable(*args, reason=reason):
                raise model.ModelUnavailable(reason)

            monkeypatch.setattr(model, "call_model", unavailable)
            assert explain(client, "Centella").status_code == status
