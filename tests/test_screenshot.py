"""Reading a wearable's screenshot by position. The screens are drawn here with made-up figures."""

import base64
import io
import shutil
from datetime import date

import pytest
from PIL import Image, ImageDraw, ImageFont

from app.body.screenshot import preview
from app.platform.ocr import Word, read_words

TODAY = date(2026, 12, 29)
CARDS = [
    ("Sleep Score", "82"), ("Recovery", "67"), ("Effort", "34"),
    ("Total Sleep", "7h 12m"), ("Steps", "8,412"), ("Total Calories", "2,180"),
]
RIGHT = {"sleep_score": 82, "recovery": 67, "effort": 34, "sleep_minutes": 432, "steps": 8412, "total_kcal": 2180}
BIG, SMALL = 130, 56


def draw(cards, placement, columns=1, gap=30, spacing=500):
    """(text, x, y, size) for each piece of text. ``gap`` separates a label from its number, ``spacing`` the cards."""
    texts = []
    for i, (label, value) in enumerate(cards):
        x, y = 90 + (i % columns) * 640, 200 + (i // columns) * spacing
        if placement == "beside":
            texts += [(label, x, y, SMALL), (value, x + (900 if columns == 1 else 400), y, SMALL)]
        elif placement == "above":
            texts += [(value, x, y, BIG), (label, x, y + BIG + gap, SMALL)]
        else:
            texts += [(label, x, y, SMALL), (value, x, y + SMALL + gap, BIG)]
    return [t for t in texts if t[0]]


def words(texts, confidence=95.0):
    result = []
    for text, x, y, size in texts:
        for word in text.split():
            width = round(len(word) * size * 0.5)
            result.append(Word(word, x, y, width, size, confidence))
            x += width + round(size * 0.3)
    return result


def lines(*rows):
    return words([(row, 0, i * 200, 40) for i, row in enumerate(rows)])


@pytest.mark.parametrize("placement", ["beside", "above", "below"])
@pytest.mark.parametrize("columns", [1, 2])
def test_reads_every_layout(placement, columns):
    result = preview(words(draw(CARDS, placement, columns)), TODAY)
    assert (result["metrics"], result["unclear"]) == (RIGHT, [])


@pytest.mark.parametrize("placement", ["above", "below"])
def test_evenly_spaced_stacks_are_read_from_the_end(placement):
    even = draw(CARDS[:3], placement, gap=60, spacing=BIG + SMALL + 120)  # as far from its label as from the next one
    result = preview(words(even), TODAY)
    assert result["metrics"] == {k: RIGHT[k] for k in ("sleep_score", "recovery", "effort")}


@pytest.mark.parametrize("placement", ["beside", "above", "below"])
@pytest.mark.parametrize("columns", [1, 2])
@pytest.mark.parametrize("spacing", [500, BIG + SMALL + 120])
@pytest.mark.parametrize("missing", range(len(CARDS)))
def test_a_number_that_was_not_read_never_shifts_the_others(placement, columns, spacing, missing):
    cards = [(label, "" if i == missing else value) for i, (label, value) in enumerate(CARDS)]
    cards.append(("Mystery Index", "55"))  # a figure this app does not know
    found = preview(words(draw(cards, placement, columns, gap=60, spacing=spacing)), TODAY)["metrics"]
    assert found.items() <= RIGHT.items()  # some may be left out, none may be wrong
    assert list(RIGHT)[missing] not in found


def test_units_goals_and_changes_are_not_the_reading():
    result = preview(lines(
        "Steps 8,412 / 10,000", "Recovery 64% +3", "Distance 5.6 km", "Active Calories 410 kcal", "Heart rate variability 54 ms",
        "SpO₂ 97%", "Deep sleep 1h 14m", "VO2 max 41.5", "9:41", "Sleep",
    ), TODAY)
    assert result["metrics"] == {
        "steps": 8412, "recovery": 64, "distance_km": 5.6, "active_kcal": 410, "hrv": 54, "spo2": 97, "deep_minutes": 74, "vo2_max": 41.5,
    }


def test_uncertain_fields_are_left_blank():
    result = preview(lines("Today", "Yesterday", "Recovery 23", "Recovery 76", "Effort 111", "Calories 300", "Distance 500 m"), TODAY)
    assert result == {"day": None, "metrics": {}, "unclear": ["recovery", "effort"]}


def test_hard_to_read_numbers_are_unclear():
    result = preview([*words([("Recovery", 0, 0, 40)]), *words([("67", 300, 0, 40)], confidence=40)], TODAY)
    assert result == {"day": None, "metrics": {}, "unclear": ["recovery"]}


def test_date_is_read_only_when_there_is_one():
    assert preview(lines("Yesterday", "Recovery 60"), TODAY)["day"] == date(2026, 12, 28)
    assert preview(lines("12 Dec 2026", "Recovery 60"), TODAY) == {"day": date(2026, 12, 12), "metrics": {"recovery": 60}, "unclear": []}


@pytest.mark.skipif(not shutil.which("tesseract"), reason="needs Tesseract")
@pytest.mark.parametrize("placement", ["beside", "above", "below"])
@pytest.mark.parametrize("columns, dark", [(1, True), (2, True), (2, False)])
def test_real_ocr(placement, columns, dark):
    image = Image.new("RGB", (1290, 3300), (12, 14, 18) if dark else (250, 250, 250))
    pen = ImageDraw.Draw(image)
    for text, x, y, size in draw(CARDS, placement, columns):
        pen.text((x, y), text, font=ImageFont.load_default(size), fill="white" if dark else "black")
    buffer = io.BytesIO()
    image.save(buffer, "PNG")
    result = preview(read_words(base64.b64encode(buffer.getvalue()).decode()), TODAY)
    assert result["metrics"].items() <= RIGHT.items()
    assert len(result["metrics"]) >= 5, result  # the odd figure may be left for the user
