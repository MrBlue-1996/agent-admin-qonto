"""Données et formatage du récap mensuel (aucune requête DB).

Décrit la forme des données du récap (RecapData, OverdueLine) et le rendu en
message Telegram. Le calcul des chiffres et l'envoi vivent dans recap.py.
"""

from dataclasses import dataclass, field

_FRENCH_MONTHS = (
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
)


@dataclass
class OverdueLine:
    number: str
    client_name: str
    days_overdue: int


@dataclass
class RecapData:
    """Tous les chiffres prêts à formater. Tous les montants en cents."""

    year: int
    month: int
    ca_encaisse_cents: int
    ca_n_minus_1_cents: int
    delta_pct: int | None  # None si N-1 = 0
    devis_envoyes: int
    devis_en_attente: int
    factures_payees: int
    ca_ytd_cents: int
    objectif_annuel_cents: int | None
    pct_objectif: int | None
    overdues: list[OverdueLine] = field(default_factory=list)


def is_inactive_month(recap: RecapData) -> bool:
    """Mois sans aucune activité — on n'envoie pas le récap (plan)."""
    return recap.ca_encaisse_cents == 0 and recap.devis_envoyes == 0 and recap.factures_payees == 0


def _format_eur_cents(cents: int) -> str:
    eur = cents // 100
    formatted = f"{eur:,}".replace(",", " ")
    return f"{formatted} €"


def format_recap_message(recap: RecapData, dashboard_url: str) -> str:
    """Formate le récap en message Telegram (texte simple, pas de Markdown
    spécial — Telegram l'affiche tel quel).
    """
    month_name = _FRENCH_MONTHS[recap.month]
    lines: list[str] = [f"Récap de {month_name} {recap.year}", ""]

    ca_line = f"- CA encaissé : {_format_eur_cents(recap.ca_encaisse_cents)}"
    if recap.delta_pct is not None:
        sign = "+" if recap.delta_pct >= 0 else ""
        prev_label = f"{month_name} {recap.year - 1}"
        ca_line += f" (vs {prev_label} : {_format_eur_cents(recap.ca_n_minus_1_cents)}, {sign}{recap.delta_pct}%)"
    lines.append(ca_line)

    devis_line = f"- Devis envoyés : {recap.devis_envoyes}"
    if recap.devis_en_attente > 0:
        devis_line += f" ({recap.devis_en_attente} en attente)"
    lines.append(devis_line)

    lines.append(f"- Factures payées : {recap.factures_payees}")

    ytd_line = f"- CA YTD : {_format_eur_cents(recap.ca_ytd_cents)}"
    if recap.pct_objectif is not None:
        ytd_line += f" ({recap.pct_objectif}% de ton objectif annuel)"
    lines.append(ytd_line)

    if recap.overdues:
        lines.append("")
        # On affiche jusqu'à 3 retards pour pas spammer.
        for ov in recap.overdues[:3]:
            lines.append(f"⚠️ Facture {ov.number} {ov.client_name} en retard depuis {ov.days_overdue} jours")

    lines.extend(["", f"→ Voir le dashboard : {dashboard_url}"])
    return "\n".join(lines)
