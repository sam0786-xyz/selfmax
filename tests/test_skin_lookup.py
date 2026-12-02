"""Product lookups: by name (search, then structuring) and by packaging photo. The model is faked."""

import base64
import io

import pytest
from PIL import Image

from app.platform import model
from app.platform.model import ModelUnavailable
from app.skin import lookup
from app.skin.lookup import ProductDraft
from tests.conftest import AUTH
from tests.test_skin import store  # noqa: F401  (fixture)

FOUND = ProductDraft(found=True, name="Example Serum", brand="Example", ingredients=["Niacinamide 10%", " ", "Zinc PCA", "Niacinamide 10%"])


@pytest.fixture
def fake_model(monkeypatch):
    seen = {}

    def search_text(task, system, prompt):
        seen["search"] = (task, prompt)
        return "Example Serum by Example: niacinamide 10%, zinc PCA.", "test-model", ["example.com", "shop.example"]

    def call_model(task, system, prompt, schema, image=None):
        seen["call"] = (task, prompt, image)
        return seen.get("draft", FOUND), "test-model"

    monkeypatch.setattr(model, "search_text", search_text)
    monkeypatch.setattr(model, "call_model", call_model)
    return seen


def photo() -> str:
    buffer = io.BytesIO()
    Image.new("RGB", (40, 30), "white").save(buffer, "JPEG")
    return base64.b64encode(buffer.getvalue()).decode()


def test_lookup_searches_then_structures_the_notes(client, store, fake_model):  # noqa: F811
    response = client.post("/v1/skin/products/lookup", headers=AUTH, json={"name": " Example Serum ", "brand": "Example"})

    assert response.status_code == 200
    assert response.json() == {
        "draft": {"found": True, "name": "Example Serum", "brand": "Example", "ingredients": ["Niacinamide 10%", "Zinc PCA"]},
        "sources": ["example.com", "shop.example"],
        "model": "test-model",
    }
    assert fake_model["search"] == ("skin.product_lookup", "Product: Example Serum\nBrand: Example")
    task, prompt, _ = fake_model["call"]
    assert task == "skin.product_notes" and "niacinamide 10%, zinc PCA" in prompt
    assert store.products() == []  # a draft only


def test_photo_is_read_and_not_stored(client, store, fake_model):  # noqa: F811
    response = client.post("/v1/skin/products/photo", headers=AUTH, json={"image_base64": photo()})
    assert response.status_code == 200
    assert response.json()["sources"] == []
    task, _, image = fake_model["call"]
    assert task == "skin.product_photo" and image is not None
    assert store.products() == []


@pytest.mark.parametrize("draft", [ProductDraft(found=False), ProductDraft(found=True, name=" ", ingredients=[])])
def test_not_found_is_422(client, store, fake_model, draft):  # noqa: F811
    fake_model["draft"] = draft
    response = client.post("/v1/skin/products/lookup", headers=AUTH, json={"name": "Nothing Real"})
    assert response.status_code == 422
    assert "by hand" in response.json()["message"]


def test_bad_photo_is_422(client, store, fake_model):  # noqa: F811
    assert client.post("/v1/skin/products/photo", headers=AUTH, json={"image_base64": "not base64!"}).status_code == 422


@pytest.mark.parametrize("reason,status", [("limit_reached", 429), ("failed", 503)])
def test_model_unavailable(client, store, monkeypatch, reason, status):  # noqa: F811
    def unavailable(*args, **kwargs):
        raise ModelUnavailable(reason)

    monkeypatch.setattr(model, "search_text", unavailable)
    assert client.post("/v1/skin/products/lookup", headers=AUTH, json={"name": "Example Serum"}).status_code == status


def test_cleaned_keeps_ten_unique_ingredients():
    draft = ProductDraft(found=True, name="X", ingredients=[f"Active {n % 12}" for n in range(20)])
    assert lookup._cleaned(draft).ingredients == [f"Active {n}" for n in range(10)]
