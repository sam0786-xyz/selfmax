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

    from app.body.store import TrainingStore
    from app.body.workouts import TrainingProfile
    from app.main import app

    monkeypatch.setattr(TrainingStore, "get", lambda self: TrainingProfile())
    with TestClient(app, base_url="https://testserver", raise_server_exceptions=False) as test_client:
        yield test_client


class MemoryStore:
    """In-memory stand-in for app.body.store.DatedStore."""

    def __init__(self, date_field="performed_on"):
        self.date_field = date_field
        self.records = {}

    def add(self, record):
        self.records[record.id] = record

    def replace(self, record, previous):
        if self.get(record.id) != previous:
            return False
        self.add(record)
        return True

    def get(self, record_id):
        return self.records.get(record_id)

    def recent(self, limit):
        ordered = sorted(self.records.values(), key=lambda r: (getattr(r, self.date_field), r.created_at), reverse=True)
        return ordered[:limit]

    def delete(self, record_id):
        return self.records.pop(record_id, None) is not None
