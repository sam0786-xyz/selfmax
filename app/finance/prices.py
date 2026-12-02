"""End-of-day prices from official whole-market files: NSE's daily bhavcopy for
stocks and ETFs (BSE's, in the same format, when NSE cannot be reached: NSE
refuses requests from some cloud networks), and AMFI's NAV file for mutual funds.

Only the public files are downloaded; nothing about the user's holdings is sent.
Each file is kept in memory for an hour (a failed download for 15 minutes), so
opening the dashboard repeatedly does not download it again.
"""

import csv
import io
import logging
import re
import zipfile
from dataclasses import dataclass
from datetime import date, datetime, timedelta

import httpx

logger = logging.getLogger("selfmax")

AMFI_URL = "https://portal.amfiindia.com/spages/NAVAll.txt"
NSE_URL = "https://nsearchives.nseindia.com/content/cm/BhavCopy_NSE_CM_0_0_0_{day:%Y%m%d}_F_0000.csv.zip"
BSE_URL = "https://www.bseindia.com/download/BhavCopy/Equity/BhavCopy_BSE_CM_0_0_0_{day:%Y%m%d}_F_0000.CSV"
USER_AGENT = "Mozilla/5.0 (compatible; selfmax-portfolio/1.0)"
TIMEOUT_S = 10
LOOKBACK_DAYS = 7  # weekends, holidays, and today's file before it is published
NSE_SERIES = ("EQ", "BE", "BZ", "SM", "ST")  # preferred in this order; block deals (BL) are never used
KEPT_FOR = timedelta(hours=1)
FAILED_KEPT_FOR = timedelta(minutes=15)
FUND_RECENT_DAYS = 30  # funds without a NAV this recent are closed or merged


class PricesUnavailable(Exception):
    pass


@dataclass(frozen=True)
class Quote:
    name: str
    price: float
    as_of: date
    source: str  # nse, bse, or amfi


def parse_amfi(text: str) -> dict[str, Quote]:
    """Scheme code -> latest NAV. Lines are `Scheme Code;ISIN;ISIN;Scheme Name;Plan;Option;NAV;Date`,
    with section headings and blank lines between them."""
    funds = {}
    for line in text.splitlines():
        fields = line.strip().split(";")
        if len(fields) != 8 or not fields[0].isdigit():
            continue
        code, _, _, scheme, plan, option, nav, day = fields
        try:
            price, as_of = float(nav), datetime.strptime(day, "%d-%b-%Y").date()
        except ValueError:
            continue  # "N.A." and similar
        if price <= 0:
            continue
        name = " - ".join(part.strip() for part in (scheme, plan, option) if part.strip())
        funds[code] = Quote(name=name, price=price, as_of=as_of, source="amfi")
    return funds


def parse_bhavcopy(data: bytes) -> dict[str, Quote]:
    """Symbol -> closing price, from one trading day's bhavcopy: NSE's is a zipped CSV, BSE's a plain one."""
    if data[:2] == b"PK":
        with zipfile.ZipFile(io.BytesIO(data)) as archive:
            data = archive.read(archive.namelist()[0])
    best: dict[str, tuple[int, Quote]] = {}
    for row in csv.DictReader(io.StringIO(data.decode("utf-8-sig"))):
        source, series = row["Src"].strip().lower(), row["SctySrs"].strip()
        if source == "nse":
            if series not in NSE_SERIES:
                continue
            rank = NSE_SERIES.index(series)
        else:
            rank = 0  # BSE lists each symbol once
        symbol = row["TckrSymb"].strip()
        if symbol in best and best[symbol][0] <= rank:
            continue
        quote = Quote(
            name=row["FinInstrmNm"].strip(), price=float(row["ClsPric"]), as_of=date.fromisoformat(row["TradDt"]), source=source
        )
        best[symbol] = (rank, quote)
    return {symbol: quote for symbol, (_, quote) in best.items()}


def download(url: str) -> bytes | None:
    """The file's bytes, or None if it does not exist (404). Raises PricesUnavailable."""
    try:
        with httpx.Client(headers={"User-Agent": USER_AGENT}, timeout=TIMEOUT_S, follow_redirects=True) as client:
            response = client.get(url)
            if response.status_code == 404:
                return None
            response.raise_for_status()
            return response.content
    except httpx.HTTPError as exc:
        status = getattr(getattr(exc, "response", None), "status_code", None)
        raise PricesUnavailable(f"{type(exc).__name__}{f' {status}' if status else ''}") from exc


def _load_funds(today: date) -> dict[str, Quote]:
    data = download(AMFI_URL)
    if data is None:
        raise PricesUnavailable("AMFI file not found")
    funds = parse_amfi(data.decode("utf-8", errors="replace"))
    if not funds:
        raise PricesUnavailable("AMFI file had no NAVs")
    return funds


def _latest_bhavcopy(url: str, today: date) -> dict[str, Quote]:
    for back in range(LOOKBACK_DAYS + 1):
        data = download(url.format(day=today - timedelta(days=back)))
        if data is not None:
            try:
                return parse_bhavcopy(data)
            except (zipfile.BadZipFile, KeyError, ValueError, IndexError, UnicodeDecodeError) as exc:
                raise PricesUnavailable(f"Bhavcopy unreadable: {type(exc).__name__}") from exc
    raise PricesUnavailable("No bhavcopy in the last week")


def _load_stocks(today: date) -> dict[str, Quote]:
    try:
        return _latest_bhavcopy(NSE_URL, today)
    except PricesUnavailable as exc:
        logger.warning("NSE prices unavailable, trying BSE: %s", exc)
        return _latest_bhavcopy(BSE_URL, today)


_kept: dict[str, tuple[datetime, dict[str, Quote] | None]] = {}


def _market(name: str, load, now: datetime) -> dict[str, Quote]:
    if name in _kept:
        loaded_at, quotes = _kept[name]
        if now - loaded_at < (KEPT_FOR if quotes is not None else FAILED_KEPT_FOR):
            if quotes is None:
                raise PricesUnavailable(f"{name} recently failed")
            return quotes
    try:
        quotes = load(now.date())
    except PricesUnavailable as exc:
        logger.warning("Prices unavailable from %s: %s", name, exc)
        _kept[name] = (now, None)
        raise
    _kept[name] = (now, quotes)
    return quotes


def stocks(now: datetime) -> dict[str, Quote]:
    """Raises PricesUnavailable."""
    return _market("nse", _load_stocks, now)


def funds(now: datetime) -> dict[str, Quote]:
    """Raises PricesUnavailable."""
    return _market("amfi", _load_funds, now)


def _words(text: str) -> list[str]:
    return re.findall(r"[a-z0-9]+", text.lower())


def _matches(words: list[str], name: str) -> bool:
    """Every query word starts a word of the name ("uti" finds UTI, not "distribution")."""
    name_words = _words(name)
    return all(any(n.startswith(w) for n in name_words) for w in words)


def search_funds(quotes: dict[str, Quote], query: str, limit: int = 15) -> list[tuple[str, Quote]]:
    """Funds whose name has every word of the query, leaving out those with no recent NAV."""
    words = _words(query)
    if not words or not quotes:
        return []
    newest = max(q.as_of for q in quotes.values())
    found = [
        (code, quote)
        for code, quote in quotes.items()
        if (newest - quote.as_of).days <= FUND_RECENT_DAYS and _matches(words, quote.name)
    ]
    return sorted(found, key=lambda item: item[1].name.lower())[:limit]


def search_stocks(quotes: dict[str, Quote], query: str, limit: int = 10) -> list[tuple[str, Quote]]:
    """Exact symbol first, then symbols starting with the query, then names containing every word."""
    words = _words(query)
    if not words:
        return []
    upper = query.strip().upper()

    def rank(symbol: str, quote: Quote) -> int | None:
        if symbol == upper:
            return 0
        if symbol.startswith(upper):
            return 1
        if _matches(words, quote.name):
            return 2
        return None

    ranked = [(r, symbol, quote) for symbol, quote in quotes.items() if (r := rank(symbol, quote)) is not None]
    return [(symbol, quote) for _, symbol, quote in sorted(ranked, key=lambda x: (x[0], x[1]))[:limit]]
