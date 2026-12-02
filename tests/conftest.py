import pytest
from fastapi.testclient import TestClient

from app.platform import config

TOKEN = "test-access-token"
AUTH = {"Authorization": f"Bearer {TOKEN}"}


@pytest.fixture
def client(monkeypatch):
    monkeypatch.setattr(config, "ACCESS_TOKEN", TOKEN)
    monkeypatch.setattr(config, "CFO_BASE_URL", "https://cfo.example.com")
    monkeypatch.setattr(config, "CFO_AUDIENCE", "https://cfo.example.com/v1/selfmax")

    from app.main import app

    with TestClient(app, base_url="https://testserver", raise_server_exceptions=False) as test_client:
        yield test_client
