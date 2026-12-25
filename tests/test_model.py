import base64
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
        self.sources = []

    def __enter__(self):
        return self

    def __exit__(self, *args):
        pass

    def post(self, url, json):
        assert url == "https://openrouter.ai/api/v1/chat/completions"
        self.calls.append(json)
        if self.error:
            raise self.error
        annotations = [{"url_citation": {"url": "https://" + host + "/product"}} for host in self.sources]
        message = {"content": self.text, "annotations": annotations}
        data = {"choices": [{"message": message, "finish_reason": "stop"}], "usage": {"cost": 0.009}}
        return SimpleNamespace(json=lambda: data, raise_for_status=lambda: None)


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
    monkeypatch.setattr(config, "OPENROUTER_API_KEY", "test-key")
    monkeypatch.setattr(config, "OPENROUTER_MODEL", "test-model")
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
    assert sent["messages"][1]["content"][0]["text"] == "my secret meal"
    assert sent["max_tokens"] == 2048
    assert sent["messages"][0]["content"] == "system text"
    assert sent["response_format"]["json_schema"]["schema"] == Answer.model_json_schema()
    assert sent["reasoning"] == {"effort": "low"}
    assert sent["provider"]["zdr"] and sent["provider"]["data_collection"] == "deny"
    assert not sent["provider"]["allow_fallbacks"]
    assert fake.ledger.recorded == [pytest.approx(0.009)]
    assert "my secret meal" not in caplog.text
    assert "cost_usd=0.00900" in caplog.text


def test_photo_task_uses_configured_model(fake):
    _, photo_model = call_model("body.meal_photo_estimate", "system", "No note.", Answer, image=jpeg_with_location())
    assert photo_model == fake.client.calls[0]["model"] == "test-model"
    assert fake.ledger.recorded == [pytest.approx(0.009)]


def test_unconfigured(monkeypatch):
    monkeypatch.setattr(config, "OPENROUTER_API_KEY", None)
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

    prompt, part = fake.client.calls[0]["messages"][1]["content"]
    assert prompt["text"] == "No note."
    url = part["image_url"]["url"]
    assert url.startswith("data:image/jpeg;base64,")
    sent = Image.open(BytesIO(base64.b64decode(url.split(",")[1])))
    assert sent.size == (1024, 512)
    assert dict(sent.getexif()) == {}


def test_image_counts_toward_the_worst_case(fake):
    # Room for a text call but not for the image allowance on top.
    input_usd, output_usd = model.INPUT_USD, model.OUTPUT_USD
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


def test_search_text_has_sources_and_no_schema(fake):
    fake.client.text = "Example serum"
    fake.client.sources = ["example.com", "shop.example", "example.com"]
    result = model.search_text("skin.product_lookup", "system text", "Example Serum")
    assert result == ("Example serum", "test-model", ["example.com", "shop.example"])
    sent = fake.client.calls[0]
    assert sent["plugins"][0]["id"] == "web"
    assert "response_format" not in sent
    assert fake.ledger.recorded == [pytest.approx(0.009)]


def test_search_only_for_search_tasks(fake):
    with pytest.raises(ModelUnavailable) as raised:
        model.search_text("body.meal_estimate", "system", "prompt")
    assert raised.value.reason == "not_approved"


def test_fields_with_a_default_are_still_asked_for(fake):
    class Draft(BaseModel):
        found: bool
        items: list[str] = []

    fake.client.text = '{"found": true}'
    assert call_model("body.meal_estimate", "system", "x", Draft)[0] == Draft(found=True)
    assert fake.client.calls[0]["response_format"]["json_schema"]["schema"]["required"] == ["found", "items"]
