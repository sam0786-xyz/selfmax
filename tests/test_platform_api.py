from app.finance import client as finance_client
from app.finance.client import FinanceUnavailable
from app.platform import config
from tests.conftest import AUTH, TOKEN


def test_health_is_public(client):
    response = client.get("/health")
    assert response.status_code == 200
    assert response.json() == {"status": "ok", "service": "selfmax"}


def test_every_response_has_request_id_and_security_headers(client):
    response = client.get("/health")
    assert len(response.headers["X-Request-ID"]) == 32
    assert response.headers["X-Content-Type-Options"] == "nosniff"
    assert response.headers["X-Frame-Options"] == "DENY"


class TestAccess:
    def test_requires_token(self, client):
        response = client.get("/v1/finance/summary")
        assert response.status_code == 401
        body = response.json()
        assert body["code"] == "http_401"
        assert body["request_id"] == response.headers["X-Request-ID"]

    def test_rejects_wrong_token(self, client):
        assert client.get("/v1/finance/summary", headers={"Authorization": "Bearer wrong"}).status_code == 401

    def test_rejects_query_string_token(self, client):
        assert client.get(f"/v1/finance/summary?token={TOKEN}").status_code == 401

    def test_refuses_everything_when_unconfigured(self, client, monkeypatch):
        monkeypatch.setattr(config, "ACCESS_TOKEN", None)
        assert client.get("/v1/finance/summary", headers=AUTH).status_code == 503

    def test_session_sets_secure_httponly_cookie(self, client):
        response = client.post("/auth/session", json={"token": TOKEN})
        assert response.status_code == 204
        cookie = response.headers["set-cookie"].lower()
        assert "httponly" in cookie and "secure" in cookie and "samesite=strict" in cookie

    def test_session_cookie_grants_access(self, client, monkeypatch):
        async def fake_fetch():
            raise FinanceUnavailable("test")

        monkeypatch.setattr(finance_client, "fetch_summary", fake_fetch)
        client.post("/auth/session", json={"token": TOKEN})
        assert client.get("/v1/finance/summary").status_code == 503  # past auth, Finance unavailable

    def test_session_rejects_wrong_token(self, client):
        response = client.post("/auth/session", json={"token": "wrong"})
        assert response.status_code == 401
        assert "set-cookie" not in response.headers

    def test_validation_errors_do_not_echo_values(self, client):
        response = client.post("/auth/session", json={"token": {"secret": "value-123"}})
        assert response.status_code == 422
        assert "value-123" not in response.text


def test_fonts_have_a_font_type(monkeypatch):
    import mimetypes

    from app import main

    monkeypatch.setattr(mimetypes, "_db", mimetypes.MimeTypes())  # built-in table only, as in the container
    assert mimetypes.guess_type("font.woff2")[0] is None
    main.register_static_types()
    assert mimetypes.guess_type("font.woff2")[0] == "font/woff2"


def test_sign_out_clears_browser_session(client):
    assert client.get("/auth/session").status_code == 401
    assert client.post("/auth/session", json={"token": TOKEN}).status_code == 204
    assert client.get("/auth/session").status_code == 204
    assert client.delete("/auth/session").status_code == 204
    assert client.get("/auth/session").status_code == 401
