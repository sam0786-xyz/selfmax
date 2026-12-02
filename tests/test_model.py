import logging
from types import SimpleNamespace

import pytest
from pydantic import BaseModel

from app.platform import config, model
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
    assert sent["config"].max_output_tokens == 1024
    assert sent["config"].system_instruction == "system text"
    assert sent["config"].thinking_config.thinking_level == "LOW"
    # 1000 input tokens; 100 output + 300 thinking, billed as output
    assert fake.ledger.recorded == [pytest.approx(1000 * 1.5e-6 + 400 * 7.5e-6)]
    assert "my secret meal" not in caplog.text
    assert "cost_usd=0.00450" in caplog.text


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
    assert fake.ledger.recorded == [pytest.approx(0.0045)]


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
