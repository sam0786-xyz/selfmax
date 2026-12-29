"""Reads a wearable app's screenshot: which number belongs to which label.

Apps place a number beside, above or below its label, so the pairing goes by
position. It is a preview the user checks, and a missing figure is better than
a wrong one: whatever fits two ways, or was hard to read, is only listed as
unclear.
"""

import re
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta

from pydantic import ValidationError

from app.body.recovery import Metrics
from app.platform.ocr import Word

LABELS = {
    "sleep_score": r"sleep score|sleep quality",
    "recovery": r"recovery(?: score)?",
    "effort": r"(?:daily )?effort(?: score)?",
    "sleep_minutes": r"total sleep(?: time| duration)?|sleep (?:time|duration)|time asleep",
    "deep_minutes": r"deep(?: sleep)?",
    "rem_minutes": r"rem(?: sleep)?",
    "steps": r"(?:total )?steps",
    "distance_km": r"distance",
    "active_kcal": r"active (?:calories|energy|kcal)",
    "resting_kcal": r"(?:resting|basal) (?:calories|energy|kcal)|bmr(?: calories)?",
    "total_kcal": r"total (?:calories|energy|kcal)(?: burned)?|tdee",
    "hrv": r"hrv|heart rate variability",
    "resting_hr": r"resting (?:heart rate|hr)|rhr",
    "stress": r"stress(?: score)?",
    "spo2": r"spo[2,.]|blood oxygen",  # a small ₂ is often read as punctuation
    "respiration": r"respiratory rate|respiration|rr",
    "training_load": r"training load",
    "vo2_max": r"vo2 max",
}
NAMES = LABELS | {"sleep": "sleep"}  # the score, or the time asleep, depending on the number
LABEL = re.compile(r"(?<!\w)(?:" + "|".join(f"(?P<{key}>{label})" for key, label in NAMES.items()) + r")(?!\w)")
DATE = re.compile(r"\b(?:\d{4}-\d{2}-\d{2}|\d{1,2}/\d{1,2}/\d{4}|\d{1,2} [a-z]{3,9},? \d{4}|yesterday|today)\b")
DURATION = re.compile(r"(?<![\w.])(\d{1,2})\s*(?:h(?:rs?)?\s*|(:))(\d{1,2})\s*(?:m(?:in)?)?(?!\w)")
# Not a goal ("/ 10,000", "goal 10,000") and not a change ("+3").
NUMBER = re.compile(r"(?<![\w.,/+-])(?<!/ )(?<!goal )(?<!target )(\d[\d,]*(?:\.\d+)?)(?=\s*(km|kcal|ms|bpm|%|/|$|\s))")
# Words that sit next to a number without being its label.
ASIDE = re.compile(
    r"k?cal|calories burned|burned|km|ms|bpm|min|hrs?|steps? goal|goal|target|avg|average|of|is|was|your"
    r"|good|fair|poor|low|high|normal|optimal|excellent|balanced|great"
)
NEAR = 1.5  # a neighbour up to this many times further than the nearest one is as likely
REACH = 4  # how far above or below, in text heights
SURE = 80  # Tesseract's confidence. Misread digits come in the 60s, right ones in the 80s and 90s
TEXT = 60  # below this, other text is an icon read as letters


@dataclass(eq=False)
class Item:
    """A label, a number, or other text, with the box around it."""

    left: float
    top: float
    right: float
    bottom: float
    key: str = ""  # which metric a label names; empty for other text
    value: float | None = None
    duration: bool = False
    clock: bool = False  # written 7:12, which may be a time of day
    metres: bool = False
    sure: bool = True
    readable: bool = True
    options: list["Item"] = field(default_factory=list)

    @property
    def height(self) -> float:
        return self.bottom - self.top


def _segments(words: list[Word]) -> list[list[Word]]:
    """Words on one line that are close together, left to right."""
    rows: list[list[Word]] = []
    for word in sorted(words, key=lambda w: w.top + w.height / 2):
        middle = word.top + word.height / 2
        row = next((r for r in rows if abs(r[0].top + r[0].height / 2 - middle) < min(r[0].height, word.height) / 2), None)
        if row is None:
            rows.append([word])
        else:
            row.append(word)
    segments = []
    for row in rows:
        row.sort(key=lambda w: w.left)
        segments.append([row[0]])
        for previous, word in zip(row, row[1:], strict=False):
            if word.left - previous.left - previous.width > max(previous.height, word.height):
                segments.append([])
            segments[-1].append(word)
    return segments


def _items(segment: list[Word]) -> list[Item]:
    text, spans = "", []
    for word in segment:
        start = len(text)
        alone = not re.search(r"[a-z] $", text)
        # Under a walk or a run, a small "effort" is that activity's. The day's own has a capital.
        text += ("activity" if word.text == "effort" and alone else word.text.lower().replace("₂", "2")) + " "
        spans.append((start, len(text) - 1, word))
    text = DATE.sub(lambda m: "\0" * len(m[0]), text)

    def item(start: int, end: int, **fields) -> Item:
        over = [w for a, b, w in spans if a < end and b > start]
        return Item(
            min(w.left for w in over), min(w.top for w in over), max(w.left + w.width for w in over), max(w.top + w.height for w in over),
            sure=min(w.confidence for w in over) >= SURE, readable=max(w.confidence for w in over) >= TEXT, **fields,
        )

    items = []

    def take(pattern: re.Pattern, make) -> None:
        nonlocal text
        for m in list(pattern.finditer(text)):
            items.append(make(m))
            text = text[: m.start()] + "\0" * len(m[0]) + text[m.end() :]

    take(LABEL, lambda m: item(m.start(), m.end(), key=m.lastgroup))
    take(DURATION, lambda m: item(
        m.start(), m.end(), duration=True, clock=bool(m[2]), value=int(m[1]) * 60 + int(m[3]) if int(m[3]) < 60 else None
    ))
    take(NUMBER, lambda m: item(m.start(1), m.end(1), value=float(m[1].replace(",", "")), metres=m[2] != "km"))
    text = ASIDE.sub(lambda m: "\0" * len(m[0]) if not text[m.end() : m.end() + 1].isalpha() else m[0], text)
    take(re.compile(r"[a-z]{3,}(?: [a-z]+)*"), lambda m: item(m.start(), m.end()))
    return [i for i in items if i.key or i.value is not None or i.duration or i.readable]


def _fits(label: Item, number: Item, beside: bool) -> bool:
    if not label.key:
        return True  # other text might be the label of anything
    if number.value is None or (number.clock and not beside):
        return False
    if label.key == "sleep":
        return number.duration or number.value in range(10, 101)  # "Sleep 7" may be hours
    if label.key.endswith("_minutes") != number.duration:
        return False
    return not (label.key == "distance_km" and number.metres)


def _distance(label: Item, number: Item, others: list[Item]) -> float | None:
    """How far apart they are along the row or column they share, or None if they share none or something is between."""
    across = min(label.right, number.right) - max(label.left, number.left)
    down = min(label.bottom, number.bottom) - max(label.top, number.top)
    beside = down > 0.4 * min(label.height, number.height)
    if not beside and across <= 0.3 * min(label.right - label.left, number.right - number.left):
        return None
    if not _fits(label, number, beside):
        return None
    gap = max(-across if beside else -down, 0)
    if beside and number.left < label.left and gap > max(label.height, number.height):
        return None  # "8,412 steps" is one phrase; further apart, the number belongs to a label on its left
    if not beside and gap > REACH * max(label.height, number.height):
        return None
    box = Item(
        min(label.left, number.left), min(label.top, number.top), max(label.right, number.right), max(label.bottom, number.bottom)
    )
    for o in others:
        x, y = (o.left + o.right) / 2, (o.top + o.bottom) / 2
        if o is not label and o is not number and box.left < x < box.right and box.top < y < box.bottom:
            return None
    return max(gap, 0.2 * label.height)


def _pair(items: list[Item]) -> dict[int, Item | None]:
    """Each label's number, by the label's position in ``items``. None: it could be more than one thing."""
    labels = [i for i in items if i.value is None and not i.duration]
    numbers = [i for i in items if i not in labels]
    gaps = {(la, n): d for la in labels for n in numbers if (d := _distance(la, n, items)) is not None}
    nearest = {i: min((d for pair, d in gaps.items() if i in pair), default=0) for i in items}
    for (label, number), gap in gaps.items():
        if gap <= NEAR * nearest[label] and gap <= NEAR * nearest[number]:
            label.options.append(number)

    # Each number has one label. Settle the labels with one option, and see what that leaves for the others.
    groups = {label: {label} for label in labels}
    for a in labels:
        for b in labels:
            if groups[a] is not groups[b] and set(a.options) & set(b.options):
                merged = groups[a] | groups[b]
                groups.update(dict.fromkeys(merged, merged))
    result: dict[Item, Item | None] = {}
    for group in {id(g): g for g in groups.values()}.values():
        left = {label: set(label.options) for label in group if label.options}
        settled: dict[Item, Item] = {}
        while single := next((la for la, options in left.items() if len(options) == 1), None):
            (number,) = left.pop(single)
            settled[single] = number
            for options in left.values():
                options.discard(number)
        fits = not left  # a label left with no number, or with a choice, casts doubt on the whole group
        result.update({la: settled.get(la) if fits else None for la in group if la.options})
    return {items.index(la): number for la, number in result.items() if la.key}


def _day(text: str, today: date) -> date | None:
    found = set()
    for raw in DATE.findall(text):
        if raw in {"today", "yesterday"}:
            found.add(today - timedelta(days=int(raw == "yesterday")))
        for fmt in ("%Y-%m-%d", "%d/%m/%Y", "%d %b %Y", "%d %B %Y"):
            try:
                found.add(datetime.strptime(raw.replace(",", ""), fmt).date())
                break
            except ValueError:
                continue
    return next(iter(found)) if len(found) == 1 else None


def preview(words: list[Word], today: date) -> dict:
    segments = _segments(words)
    items = [item for segment in segments for item in _items(segment)]
    found: dict[str, set] = {}
    unclear = set()
    for index, number in _pair(items).items():
        key = items[index].key
        if key == "sleep":
            key = "sleep_score" if number and not number.duration else "sleep_minutes"
        if number is None or not number.sure:
            unclear.add(key)
        else:
            found.setdefault(key, set()).add(number.value)
    values = {}
    for key, options in found.items():
        try:
            (value,) = options
            values[key] = getattr(Metrics(**{key: value}), key)
        except (ValueError, ValidationError):
            unclear.add(key)
    day = _day("\n".join(" ".join(w.text for w in s).lower() for s in segments), today)
    return {"day": day, "metrics": {k: v for k, v in values.items() if k not in unclear}, "unclear": [k for k in LABELS if k in unclear]}
