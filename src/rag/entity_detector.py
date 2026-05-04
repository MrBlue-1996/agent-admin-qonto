"""Detect business entities in French text to decide whether to index a message."""

from __future__ import annotations

import re
from datetime import date, timedelta

AMOUNT_PATTERN = re.compile(r"\d+[\s.,]?\d*\s*(?:euros?|EUR|€|k)", re.IGNORECASE)
DATE_PATTERN = re.compile(
    r"\d{1,2}[/\-.]\d{1,2}"
    r"|\b(?:janvier|février|mars|avril|mai|juin|juillet|août|septembre|octobre|novembre|décembre"
    r"|lundi|mardi|mercredi|jeudi|vendredi|samedi|dimanche)\b",
    re.IGNORECASE,
)
CLIENT_KEYWORDS = [
    "client",
    "projet",
    "contrat",
    "devis",
    "facture",
    "livraison",
    "réunion",
    "rdv",
]

_MONTH_MAP: dict[str, int] = {
    "janvier": 1,
    "février": 2,
    "mars": 3,
    "avril": 4,
    "mai": 5,
    "juin": 6,
    "juillet": 7,
    "août": 8,
    "septembre": 9,
    "octobre": 10,
    "novembre": 11,
    "décembre": 12,
}

_WEEKDAY_MAP: dict[str, int] = {
    "lundi": 0,
    "mardi": 1,
    "mercredi": 2,
    "jeudi": 3,
    "vendredi": 4,
    "samedi": 5,
    "dimanche": 6,
}

_EXTRACT_AMOUNT = re.compile(
    r"(?P<integer>\d{1,3}(?:[\s ]\d{3})+|\d+)"
    r"(?:[,.](?P<decimals>\d{1,2}))?"
    r"\s*(?P<mult>[kK])?"
    r"\s*(?P<cur>€|euros?|EUR|\$|USD|£|GBP|balles)?",
    re.IGNORECASE,
)

_EXTRACT_CLIENT = re.compile(
    r"(?:pour|de|du|client|chez)\s+(?:la\s+société\s+|la\s+|le\s+|l')?(?P<name>[A-ZÀ-Ü][A-Za-zÀ-ü&.\-]+(?:\s+[A-ZÀ-Ü][A-Za-zÀ-ü&.\-]+)*)",
)

_EXTRACT_DATE_DMY = re.compile(
    r"(?P<day>\d{1,2})/(?P<month>\d{1,2})(?:/(?P<year>\d{2,4}))?",
)

_EXTRACT_DATE_MONTH_NAME = re.compile(
    r"(?:(?P<day>\d{1,2})\s+)?(?P<month>" + "|".join(_MONTH_MAP) + r")(?:\s+(?P<year>\d{4}))?",
    re.IGNORECASE,
)

_EXTRACT_RELATIVE = re.compile(
    r"\b(?P<rel>demain|après[- ]demain|la\s+semaine\s+prochaine)\b"
    r"|(?P<weekday>" + "|".join(_WEEKDAY_MAP) + r")\s+prochain",
    re.IGNORECASE,
)

_CURRENCY_SYMBOLS: dict[str, str] = {
    "€": "EUR",
    "euro": "EUR",
    "euros": "EUR",
    "eur": "EUR",
    "$": "USD",
    "usd": "USD",
    "£": "GBP",
    "gbp": "GBP",
    "balles": "EUR",
}


def contains_business_entity(text: str) -> bool:
    """Return True if *text* contains at least one recognisable business entity."""
    if AMOUNT_PATTERN.search(text):
        return True
    if DATE_PATTERN.search(text):
        return True
    return any(kw in text.lower() for kw in CLIENT_KEYWORDS)


def should_index(text: str) -> bool:
    """Return True if *text* should be stored in the vector memory."""
    if len(text.split()) > 5:
        return True
    return contains_business_entity(text)


def _resolve_currency(raw: str | None) -> str | None:
    if not raw:
        return None
    return _CURRENCY_SYMBOLS.get(raw.lower())


def _parse_amount(text: str) -> tuple[float | None, str | None]:
    best: tuple[float | None, str | None] = (None, None)
    for m in _EXTRACT_AMOUNT.finditer(text):
        cur_raw = m.group("cur")
        if not cur_raw and not m.group("mult"):
            continue
        integer_str = re.sub(r"[\s ]", "", m.group("integer"))
        value = float(integer_str)
        if m.group("decimals"):
            value += float(m.group("decimals")) / (10 ** len(m.group("decimals")))
        if m.group("mult"):
            value *= 1000
        currency = _resolve_currency(cur_raw)
        if currency is None and cur_raw is None:
            currency = "EUR"
        if best[0] is None or value > best[0]:
            best = (value, currency)
    return best


def _parse_client(text: str) -> str | None:
    m = _EXTRACT_CLIENT.search(text)
    if not m:
        return None
    name = m.group("name").strip()
    stopwords = {"Le", "La", "Les", "De", "Du", "Des", "Un", "Une", "En", "Au"}
    if name in stopwords:
        return None
    return name


def _parse_date(text: str, today: date | None = None) -> str | None:
    today = today or date.today()

    m = _EXTRACT_RELATIVE.search(text)
    if m:
        rel = (m.group("rel") or "").lower().strip()
        weekday_name = (m.group("weekday") or "").lower().strip()
        if rel == "demain":
            return (today + timedelta(days=1)).isoformat()
        if rel.startswith("après"):
            return (today + timedelta(days=2)).isoformat()
        if "semaine prochaine" in rel:
            days_until_monday = (7 - today.weekday()) % 7 or 7
            return (today + timedelta(days=days_until_monday)).isoformat()
        if weekday_name in _WEEKDAY_MAP:
            target_wd = _WEEKDAY_MAP[weekday_name]
            delta = (target_wd - today.weekday()) % 7 or 7
            return (today + timedelta(days=delta)).isoformat()

    if not m and (
        weekday_match := re.search(
            r"(?P<weekday>" + "|".join(_WEEKDAY_MAP) + r")\s+prochain",
            text,
            re.IGNORECASE,
        )
    ):
        target_wd = _WEEKDAY_MAP[weekday_match.group("weekday").lower()]
        delta = (target_wd - today.weekday()) % 7 or 7
        return (today + timedelta(days=delta)).isoformat()

    m = _EXTRACT_DATE_DMY.search(text)
    if m:
        day = int(m.group("day"))
        month = int(m.group("month"))
        year_str = m.group("year")
        year = today.year
        if year_str:
            year = int(year_str)
            if year < 100:
                year += 2000
        try:
            return date(year, month, day).isoformat()
        except ValueError:
            pass

    m = _EXTRACT_DATE_MONTH_NAME.search(text)
    if m:
        month = _MONTH_MAP[m.group("month").lower()]
        year = int(m.group("year")) if m.group("year") else today.year
        day = int(m.group("day")) if m.group("day") else 1
        try:
            return date(year, month, day).isoformat()
        except ValueError:
            pass

    return None


def extract_entities(text: str, *, today: date | None = None) -> dict:
    """Extract structured entities from *text*.

    Returns a dict with only the keys that were found (``client_name``,
    ``amount``, ``currency``, ``reference_date``).  Empty dict when nothing
    is detected.
    """
    result: dict[str, object] = {}

    amount, currency = _parse_amount(text)
    if amount is not None:
        result["amount"] = amount
    if currency is not None:
        result["currency"] = currency

    client = _parse_client(text)
    if client is not None:
        result["client_name"] = client

    ref_date = _parse_date(text, today=today)
    if ref_date is not None:
        result["reference_date"] = ref_date

    return result
