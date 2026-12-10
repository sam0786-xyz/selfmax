import logging
from io import BytesIO
from types import SimpleNamespace

import pytest
from PIL import Image
from pydantic import BaseModel

from app.platform import config, model
from app.platform.images import InvalidImage
from app.platform.model import DataClass, ModelUnavailable, Task, Usage, call_model


class Answer(BaseModel):
    value: int


class FakeClient:
    def __init__(self, text='{"value": 7}', error=None):
        self.text, self.error, self.calls = text, error, []
        self.models = self

    def generate_content(self, **kwargs):
        self.calls.append(kwargs)
        if self.error:
            raise self.error
        usage = SimpleNamespace(prompt_token_count=1000, candidates_token_count=100, thoughts_token_count=300)
        return SimpleNamespace(text=self.text, usage_metadata=usage)


class MemoryLedger:
    def __init__(self, daily=None, monthly=None):
        self.daily, self.monthly, self.recorded = daily or Usage(), monthly or Usage(), []

    def totals(self, day, month):
        return self.daily, self.monthly

    def record(self, day, month, cost_usd):
        self.recorded.append(cost_usd)


@pytest.fixture
def fake(monkeypatch):
    client, ledger = FakeClient(), MemoryLedger()
    monkeypatch.setattr(model, "get_client", lambda: client)
    monkeypatch.setattr(model, "get_ledger", lambda: ledger)
    monkeypatch.setattr(config, "GEMINI_MODEL", "test-model")
    return SimpleNamespace(client=client, ledger=ledger)


def call(prompt="two rotis"):
    return call_model("body.meal_estimate", "system text", prompt, Answer)


def test_returns_validated_output_and_records_cost(fake, caplog):
    caplog.set_level(logging.INFO, logger="selfmax")
    output, model_name = call("my secret meal")

    assert output == Answer(value=7)
    assert model_name == "test-model"
    sent = fake.client.calls[0]
    assert sent["model"] == "test-model"
    assert sent["contents"] == "my secret meal"
    assert sent["config"].max_output_tokens == 2048
    assert sent["config"].system_instruction == "system text"
    assert sent["config"].thinking_config.thinking_level == "LOW"
    # 1000 input tokens; 100 output + 300 thinking, billed as output. A model without a listed
    # price is counted at the highest listed price.
    assert fake.ledger.recorded == [pytest.approx(1000 * 3e-6 + 400 * 15e-6)]
    assert "my secret meal" not in caplog.text
    assert "cost_usd=0.00900" in caplog.text


def test_photo_task_uses_its_own_model_at_its_price(fake, monkeypatch):
    _, photo_model = call_model("body.meal_photo_estimate", "system", "No note.", Answer, image=jpeg_with_location())
    assert photo_model == fake.client.calls[0]["model"] == model.PHOTO_MODEL == "gemini-4-neon"
    assert fake.ledger.recorded[-1] == pytest.approx(1000 * 3e-6 + 400 * 15e-6)
    monkeypatch.setattr(config, "GEMINI_MODEL", "gemini-4-hydrogen")
    assert call()[1] == "gemini-4-hydrogen"  # text tasks keep the configured model
    assert fake.ledger.recorded[-1] == pytest.approx(1000 * 1.5e-6 + 400 * 7.5e-6)


def test_unconfigured(monkeypatch):
    monkeypatch.setattr(model, "get_client", lambda: None)
    with pytest.raises(ModelUnavailable) as raised:
        call()
    assert raised.value.reason == "not_configured"


@pytest.mark.parametrize(
    "daily, monthly",
    [
        (Usage(calls=model.DAILY_CALLS), Usage()),
        (Usage(), Usage(calls=model.MONTHLY_CALLS)),
        (Usage(cost_usd=model.DAILY_USD - 0.001), Usage()),  # the worst case would cross the limit
        (Usage(), Usage(cost_usd=model.MONTHLY_USD - 0.001)),
    ],
)
def test_limits_refuse_before_calling(fake, daily, monthly):
    fake.ledger.daily, fake.ledger.monthly = daily, monthly
    with pytest.raises(ModelUnavailable) as raised:
        call()
    assert raised.value.reason == "limit_reached"
    assert fake.client.calls == []
    assert fake.ledger.recorded == []


def test_invalid_output_is_refused_but_still_counted(fake):
    fake.client.text = '{"value": "seven"}'
    with pytest.raises(ModelUnavailable) as raised:
        call()
    assert raised.value.reason == "invalid_output"
    assert fake.ledger.recorded == [pytest.approx(0.009)]


def test_api_error_is_counted_as_a_call(fake):
    fake.client.error = RuntimeError("boom")
    with pytest.raises(ModelUnavailable) as raised:
        call()
    assert raised.value.reason == "failed"
    assert fake.ledger.recorded == [0.0]


def test_highly_sensitive_task_is_refused(fake, monkeypatch):
    monkeypatch.setitem(model.TASKS, "test.sensitive", Task(DataClass.HIGHLY_SENSITIVE, max_output_tokens=100))
    with pytest.raises(ModelUnavailable) as raised:
        call_model("test.sensitive", "system", "data", Answer)
    assert raised.value.reason == "not_approved"
    assert fake.client.calls == []


def jpeg_with_location() -> bytes:
    exif = Image.Exif()
    exif.get_ifd(0x8825).update({1: "N", 2: (28.0, 36.0, 50.0)})
    out = BytesIO()
    Image.new("RGB", (2000, 1000), "orange").save(out, format="JPEG", exif=exif)
    return out.getvalue()


def test_image_is_cleaned_before_it_is_sent(fake):
    call_model("body.meal_photo_estimate", "system", "No note.", Answer, image=jpeg_with_location())

    part, prompt = fake.client.calls[0]["contents"]
    assert prompt == "No note."
    assert part.inline_data.mime_type == "image/jpeg"
    sent = Image.open(BytesIO(part.inline_data.data))
    assert sent.size == (1024, 512)
    assert dict(sent.getexif()) == {}


def test_image_counts_toward_the_worst_case(fake):
    # Room for a text call but not for the image allowance on top.
    input_usd, output_usd = model.prices(model.PHOTO_MODEL)
    text_worst = len("systemNo note.") * input_usd + 2048 * output_usd
    fake.ledger.daily = Usage(cost_usd=model.DAILY_USD - text_worst - 0.001)
    call_model("body.meal_photo_estimate", "system", "No note.", Answer)
    with pytest.raises(ModelUnavailable):
        call_model("body.meal_photo_estimate", "system", "No note.", Answer, image=jpeg_with_location())


def test_unreadable_image_is_refused_before_anything_else(fake):
    with pytest.raises(InvalidImage):
        call_model("body.meal_photo_estimate", "system", "No note.", Answer, image=b"junk")
    assert fake.client.calls == []
    assert fake.ledger.recorded == []


class SearchClient(FakeClient):
    """A grounded plain-text reply, with the queries run and the sites used."""

    def generate_content(self, **kwargs):
        response = super().generate_content(**kwargs)
        web = [SimpleNamespace(web=SimpleNamespace(title=t)) for t in ("example.com", "shop.example", "example.com")]
        grounding = SimpleNamespace(web_search_queries=["q1", "q2"], grounding_chunks=web)
        response.candidates = [SimpleNamespace(grounding_metadata=grounding)]
        response.text = "Example Serum by Example: Niacinamide 10%"
        return response


def test_search_text_uses_google_search_without_a_schema(fake, monkeypatch):
    client = SearchClient()
    monkeypatch.setattr(model, "get_client", lambda: client)

    text, model_name, sources = model.search_text("skin.product_lookup", "system text", "Example Serum")

    assert (text, model_name, sources) == ("Example Serum by Example: Niacinamide 10%", "test-model", ["example.com", "shop.example"])
    sent = client.calls[0]["config"]
    assert sent.tools[0].google_search is not None
    assert sent.response_json_schema is None  # the model rarely searches when asked for structured output
    # tokens as before, plus 2 search queries at $14 per 1000
    assert fake.ledger.recorded == [pytest.approx(1000 * 3e-6 + 400 * 15e-6 + 2 * 0.014)]


def test_search_only_for_search_tasks(fake):
    with pytest.raises(ModelUnavailable) as raised:
        model.search_text("body.meal_estimate", "system", "prompt")
    assert raised.value.reason == "not_approved"
