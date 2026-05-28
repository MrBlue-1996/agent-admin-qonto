"""Helpers d'affichage des KPIs admin : formatage FR des montants, mois, tokens.

Formatage pur (aucune requête DB) — séparé des agrégations SQL de admin_kpis.
"""

from decimal import Decimal

_FR_MONTHS = [
    "",
    "janvier",
    "février",
    "mars",
    "avril",
    "mai",
    "juin",
    "juillet",
    "août",
    "septembre",
    "octobre",
    "novembre",
    "décembre",
]


def fr_month_label(year: int, month: int) -> str:
    return f"{_FR_MONTHS[month]} {year}"


def fr_eur(amount: Decimal | float | int) -> str:
    """Format `amount` (en €) avec 2 décimales, séparateur français."""
    d = Decimal(str(amount or 0)).quantize(Decimal("0.01"))
    sign = "-" if d < 0 else ""
    abs_str = f"{abs(d):,.2f}"
    # 1,234.56 -> 1 234,56
    int_part, frac = abs_str.split(".")
    int_part = int_part.replace(",", " ")
    return f"{sign}{int_part},{frac} €"


def humanize_tokens(n: int) -> str:
    """Format des chiffres de tokens : 12_345 → '12 345', 1_234_567 → '1,23 M'."""
    if n >= 1_000_000:
        return f"{n / 1_000_000:.2f} M".replace(".", ",")
    if n >= 10_000:
        return f"{n // 1000} k"
    s = f"{n:,}".replace(",", " ")
    return s


def variation_label(current: Decimal, previous: Decimal) -> str | None:
    """Retourne un label genre '+12,4 %' ou '-3,1 %', ou None si previous=0."""
    if previous == 0:
        return None
    delta = ((current - previous) / previous) * Decimal("100")
    sign = "+" if delta >= 0 else ""
    return f"{sign}{delta:.1f} %".replace(".", ",")
