"""The app's Firestore client, created on first use so tests and local runs import without credentials."""

from google.cloud import firestore

_client: firestore.Client | None = None


def client() -> firestore.Client:
    global _client
    if _client is None:
        _client = firestore.Client()  # project and credentials from the Cloud Run environment
    return _client
