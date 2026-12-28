import asyncio
import json

import httpx
import pytest

from app import today
from app.finance import client as finance_client
from app.finance.client import FinanceSummary, FinanceUnavailable, fetch_summary
from app.platform import config
from tests.conftest import AUTH

SUMMARY = {
    "schema_version": 1,
    "current_balance": 4200,
    "days_left": 12,
    "month": "2026-12",
    "spending_by_category": {"Food": 300},
    "spending_complete": True,
    "pending_review_count": 1,
    "data_updated_at": "2026-12-02T10:00:00+05:30",
}


def cfo_transport(summary_status=200, summary_body=None, metadata_status=200, seen=None):
    """Fake metadata server and CFO. Records the requests it receives in ``seen``."""

    def handler(request: httpx.Request) -> httpx.Response:
        if seen is not None:
            seen.append(request)
        if request.url.host == "metadata.google.internal":
            return httpx.Response(metadata_status, text="fake-id-token")
        body = SUMMARY if summary_body is None else summary_body
        return httpx.Response(summary_status, content=json.dumps(body))

    return httpx.MockTransport(handler)


@pytest.fixture
def configured(monkeypatch):
    monkeypatch.setattr(config, "CFO_BASE_URL", "https://cfo.example.com/")
    monkeypatch.setattr(config, "CFO_AUDIENCE", "https://cfo.example.com/v1/selfmax")


def fetch(transport):
    return asyncio.run(fetch_summary(transport))


class TestClient:
    def test_fetches_with_id_token_for_the_cfo_audience(self, configured):
        seen = []
        summary = fetch(cfo_transport(seen=seen))

        assert summary.current_balance == 4200
        metadata_request, cfo_request = seen
        assert metadata_request.headers["Metadata-Flavor"] == "Google"
        assert metadata_request.url.params["audience"] == "https://cfo.example.com/v1/selfmax"
        assert str(cfo_request.url) == "https://cfo.example.com/v1/selfmax/finance-summary"
        assert cfo_request.headers["Authorization"] == "Bearer fake-id-token"

    def test_unconfigured_is_unavailable(self, monkeypatch):
        monkeypatch.setattr(config, "CFO_BASE_URL", None)
        with pytest.raises(FinanceUnavailable):
            fetch(cfo_transport())

    @pytest.mark.parametrize(
        "transport",
        [
            cfo_transport(metadata_status=404),  # no metadata server (local machine)
            cfo_transport(summary_status=503),  # CFO not configured for SELFMAX
            cfo_transport(summary_status=403),  # wrong service account
            cfo_transport(summary_body={**SUMMARY, "schema_version": 2}),  # contract changed
            cfo_transport(summary_body={"oops": True}),
        ],
    )
    def test_failures_are_unavailable(self, configured, transport):
        with pytest.raises(FinanceUnavailable):
            fetch(transport)

    def test_unknown_fields_are_ignored_and_their_names_logged(self, configured, caplog):
        card = {
            "available_limit": 900,
            "available_limit_at": "2026-01-05T10:00:00+05:30",
            "spent_this_month": 100,
            "tracking_since": "2026-01-01T09:00:00+05:30",
            "last_merchant": "ACME STORE",
        }
        summary = fetch(cfo_transport(summary_body={**SUMMARY, "transactions": [{"amount": 123}], "card": card}))

        assert summary.current_balance == 4200 and summary.card.available_limit == 900
        assert "transactions" not in summary.model_dump() and "last_merchant" not in summary.model_dump()["card"]
        assert "fields this version ignores: transactions, card.last_merchant" in caplog.text
        assert "123" not in caplog.text and "ACME" not in caplog.text

    def test_network_error_is_unavailable(self, configured):
        def handler(request):
            raise httpx.ConnectTimeout("timed out")

        with pytest.raises(FinanceUnavailable):
            fetch(httpx.MockTransport(handler))


class TestSharedRequest:
    """Opening the dashboard asks for the summary three times at once: the CFO is asked once."""

    def test_callers_share_a_running_request_and_a_later_one_asks_again(self, configured):
        seen = []

        async def slow(request):
            seen.append(request.url.host)
            await asyncio.sleep(0.02)
            return cfo_transport().handler(request)

        async def scenario():
            transport = httpx.MockTransport(slow)
            impatient = asyncio.create_task(asyncio.wait_for(fetch_summary(transport), 0.01))
            answers = await asyncio.gather(fetch_summary(transport), fetch_summary(transport))
            with pytest.raises(TimeoutError):
                await impatient  # giving up did not stop it for the others
            assert [a.current_balance for a in answers] == [4200, 4200] and seen.count("cfo.example.com") == 1
            await fetch_summary(transport)
            assert seen.count("cfo.example.com") == 2

        asyncio.run(scenario())

    def test_a_failure_is_not_reused(self, configured):
        async def scenario():
            with pytest.raises(FinanceUnavailable):
                await fetch_summary(cfo_transport(summary_status=503))
            assert (await fetch_summary(cfo_transport())).current_balance == 4200

        asyncio.run(scenario())

    def test_waits_for_a_sleeping_cfo(self):
        assert finance_client.CFO_TIMEOUT_S >= 15
        assert today.AGENT_TIMEOUT_S > finance_client.METADATA_TIMEOUT_S + finance_client.CFO_TIMEOUT_S


class TestRoute:
    def test_returns_summary(self, client, monkeypatch):
        async def fake_fetch():
            return FinanceSummary.model_validate(SUMMARY)

        monkeypatch.setattr(finance_client, "fetch_summary", fake_fetch)
        response = client.get("/v1/finance/summary", headers=AUTH)
        assert response.status_code == 200
        assert response.json()["spending_by_category"] == {"Food": 300}

    def test_balance_history_passes_through(self, client, monkeypatch):
        history = [{"date": "2026-12-01", "balance": 5000}, {"date": "2026-12-02", "balance": 4200}]

        async def fake_fetch():
            return FinanceSummary.model_validate({**SUMMARY, "balance_history": history})

        monkeypatch.setattr(finance_client, "fetch_summary", fake_fetch)
        assert client.get("/v1/finance/summary", headers=AUTH).json()["balance_history"] == history
        assert FinanceSummary.model_validate(SUMMARY).balance_history == []  # an older CFO sends none

    def test_unavailable_is_503_error_response(self, client, monkeypatch):
        async def fake_fetch():
            raise FinanceUnavailable("HTTPStatusError 403")

        monkeypatch.setattr(finance_client, "fetch_summary", fake_fetch)
        response = client.get("/v1/finance/summary", headers=AUTH)
        assert response.status_code == 503
        assert response.json() == {
            "code": "http_503",
            "message": "Finance is unavailable.",
            "request_id": response.headers["X-Request-ID"],
        }
