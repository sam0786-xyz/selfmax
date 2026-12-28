"""Local, preview-only reads of holdings screenshots and ICICI Direct trade CSVs."""

import csv
import io
import math
import re
from datetime import datetime
from typing import Literal

from fastapi import HTTPException
from pydantic import Field

from app.platform.ocr import read_image as read_image
from app.platform.schemas import StrictModel


class Upload(StrictModel):
    kind: Literal["stock", "fund", "trades"]
    data: str = Field(min_length=1, max_length=12_000_000)


QUANTITY = r"\b(?:qty|quantity|units?|shares?)\b"
COST = r"\b(?:avg|average|invested|investment|cost)\b"
NUMBER = r"\d[\d,]*(?:\.\d+)?"
LABEL = re.compile(
    rf"({QUANTITY}|{COST})\.?(?:\s+(?:buy|purchase))?(?:\s+(?:price|amount|cost|nav|value))?[\s.:₹=|-]*(?:rs\.?\s*)?({NUMBER})",
    re.I,
)


def screenshot_rows(text: str, kind: str) -> list[dict]:
    """Read labelled cards or tables with explicit column headings. Never guess cost from market value."""
    rows = []
    name, fields, columns = "", {}, []
    for line in [*text.splitlines(), "END"]:
        line = line.strip(" |")
        if not line:
            continue
        matches = list(LABEL.finditer(line))
        prefix = line[:matches[0].start()].strip(" |-") if matches else line
        if prefix and re.search("[A-Za-z]", prefix):
            if name and fields:
                rows.append({"name": name, **fields})
            name, fields = prefix, {}
        if matches:
            for match in matches:
                key = "quantity" if re.match(QUANTITY, match[1], re.I) else "cost"
                if key == "cost":
                    fields["basis"] = match[1].lower()
                fields[key] = float(match[2].replace(",", ""))
            continue
        if re.search(QUANTITY, line, re.I) and re.search(COST, line, re.I):
            columns = re.findall(rf"{QUANTITY}|{COST}|\b(?:ltp|current|market|returns?|gain|p&l|profit|change)\b", line, re.I)
            name = ""
            continue
        if columns and line != "END":
            numbers = list(re.finditer(rf"(?<!\w){NUMBER}", line))
            if len(numbers) < len(columns):
                continue
            title = line[:numbers[0].start()].strip(" |₹-")
            if not title:
                continue
            row = {"name": title}
            for label, number in zip(columns, numbers, strict=False):
                if re.match(QUANTITY, label, re.I):
                    row["quantity"] = float(number[0].replace(",", ""))
                if re.match(COST, label, re.I):
                    row["basis"] = label.lower()
                    row["cost"] = float(number[0].replace(",", ""))
            rows.append(row)
            name, fields = "", {}
    for item in rows:
        label = item.pop("basis", "")
        if "cost" in item and item.get("quantity"):
            if kind == "fund" and label.startswith("av"):
                item["cost"] = round(item["cost"] * item["quantity"], 2)
            if kind == "stock" and label.startswith("invest"):
                item["cost"] = round(item["cost"] / item["quantity"], 6)
        elif (kind == "fund" and label.startswith("av")) or (kind == "stock" and label.startswith("invest")):
            item.pop("cost", None)
    if len(rows) > 100:
        raise HTTPException(422, "Crop the screenshot to at most 100 rows.")
    return rows


def trade_rows(data: str) -> list[dict]:
    rows = []
    headers = {}
    try:
        records = list(csv.reader(io.StringIO(data)))
    except csv.Error:
        raise HTTPException(422, "Use a CSV export of the Trade Book.")
    for number, line in enumerate(records, 1):
        if not headers:
            fields = {re.sub("[^a-z]", "", value.lower()): i for i, value in enumerate(line)}
            if "tradedate" in fields:
                headers = fields
            continue
        if not any(line):
            continue

        def get(*names, values=line, headers=headers):
            return next((values[headers[n]].strip() for n in names if n in headers and headers[n] < len(values)), "")

        action = get("action", "buysell", "tradetype").lower()
        day = get("tradedate")
        if not action and not day:
            continue  # a total or a note, not a trade
        action = {"b": "buy", "s": "sell"}.get(action, action)
        if action not in ("buy", "sell"):
            raise HTTPException(422, f"Row {number}: the action must be Buy or Sell. Nothing was imported.")
        for fmt in ("%d-%b-%Y", "%d/%m/%Y", "%d-%m-%Y", "%Y-%m-%d", "%d-%b-%y"):
            try:
                day = datetime.strptime(day, fmt).date().isoformat()
                break
            except ValueError:
                continue
        else:
            raise HTTPException(422, "Unrecognised Trade Date. Use day/month/year.")
        try:
            quantity = float(get("quantity", "qty").replace(",", ""))
            cost = float(get("price", "tradeprice", "rate").replace(",", ""))
            name = get("stockcode", "stock", "symbol")
            if not name or not all(n > 0 and math.isfinite(n) for n in (quantity, cost)):
                raise ValueError
            rows.append(dict(name=name, side=action, day=day, quantity=quantity, cost=cost))
        except ValueError:
            raise HTTPException(422, "Check Quantity and Price in the equity Trade Book CSV.")
    if len(rows) > 100:
        raise HTTPException(422, "Choose a shorter date range, up to 100 trades.")
    return sorted(rows, key=lambda r: r["day"])
