import importlib.util
import json
from datetime import UTC, datetime
from pathlib import Path

import pytest

spec = importlib.util.spec_from_file_location("firestore_backup", Path(__file__).parents[1] / "scripts" / "firestore_backup.py")
backup = importlib.util.module_from_spec(spec)
spec.loader.exec_module(backup)


def test_values_round_trip_through_json():
    value = {
        "name": "Example",
        "count": 3,
        "ratio": 0.5,
        "done": False,
        "missing": None,
        "at": datetime(2026, 1, 5, 10, 0, 0, 123456, tzinfo=UTC),
        "raw": b"\x00\xff",
        "items": [{"at": datetime(2026, 1, 6, tzinfo=UTC)}, "x"],
    }
    assert backup.decode(json.loads(json.dumps(backup.encode(value)))) == value


@pytest.mark.parametrize("value", [object(), {"__type": "timestamp"}, [{1, 2}]])
def test_values_it_cannot_restore_exactly_fail(value):
    with pytest.raises(TypeError):
        backup.encode(value)
