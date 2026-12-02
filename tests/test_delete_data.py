import importlib.util
import sys
from pathlib import Path

SCRIPTS = Path(__file__).parents[1] / "scripts"
sys.path.insert(0, str(SCRIPTS))
spec = importlib.util.spec_from_file_location("delete_data", SCRIPTS / "delete_data.py")
delete_data = importlib.util.module_from_spec(spec)
spec.loader.exec_module(delete_data)


class Ref:
    def __init__(self, collection, id):
        self.parent, self.id = collection, id


class Snapshot:
    def __init__(self, ref, data):
        self.reference, self.data = ref, data


class Collection:
    def __init__(self, id, docs=None):
        self.id, self.docs = id, docs or {}
        self.filter = None

    def where(self, filter):
        self.filter = filter
        return self

    def stream(self):
        field, value = self.filter.field_path, self.filter.value
        for doc_id, data in self.docs.items():
            for part in field.split("."):
                data = data.get(part, {})
            if data == value:
                yield Snapshot(Ref(self, doc_id), None)


class FakeDb:
    def __init__(self, collections):
        self.by_id = {c.id: c for c in collections}

    def collections(self):
        return list(self.by_id.values())

    def collection(self, id):
        return self.by_id.setdefault(id, Collection(id))


def make_db():
    return FakeDb(
        [
            Collection("skin_products"),
            Collection("skin_routines"),
            Collection("skincare_notes"),  # not "skin_": kept
            Collection("body_meals"),
            Collection(
                "platform_recommendations",
                {"r1": {"recommendation": {"agent": "skin"}}, "r2": {"recommendation": {"agent": "finance"}}},
            ),
            Collection("platform_audit", {"a1": {"agent": "skin"}, "a2": {"agent": "body"}}),
            Collection("platform_model_usage"),
        ]
    )


def test_a_domain_is_its_collections_and_its_shared_records():
    collections, documents = delete_data.plan(make_db(), "skin")

    assert [c.id for c in collections] == ["skin_products", "skin_routines"]
    assert sorted(f"{d.parent.id}/{d.id}" for d in documents) == ["platform_audit/a1", "platform_recommendations/r1"]


def test_all_is_every_collection():
    collections, documents = delete_data.plan(make_db(), None)

    assert len(collections) == 7 and documents == []
