"""Model routing — read-heavy → Haiku, write-heavy or analytical → Sonnet."""

import re

ANALYTICAL_KEYWORDS = (
    "analyse", "synthèse", "synthese", "compare", "tendance", "bilan", "récap", "recap", "optimise",
    "entreprise", "siren", "siret", "société", "societe",
)

_WRITE_VERBS = (
    "crée",
    "creer",
    "créer",
    "crees",
    "envoie",
    "envoyer",
    "envoies",
    "envois",
    "valide",
    "valider",
    "valides",
    "finalise",
    "finaliser",
    "finalises",
    "marque",
    "marquer",
    "marques",
    "annule",
    "annuler",
    "annules",
    "modifie",
    "modifier",
    "modifies",
    "paye",
    "payer",
    "payes",
    "ajoute",
    "ajouter",
    "ajoutes",
    "facture",
    "facturer",
)

_WRITE_OBJECTS = ("devis", "facture", "client", "article", "produit", "paiement")

_WRITE_PATTERN = re.compile(
    r"\b(?:" + "|".join(_WRITE_VERBS) + r")\b.{0,40}\b(?:" + "|".join(_WRITE_OBJECTS) + r")\b",
    re.IGNORECASE,
)

_SHORT_CONFIRM = re.compile(r"^\s*(oui|ok|d'accord|vas-y|go|envoie|valide|confirme)[\s.!,]*$", re.IGNORECASE)


def is_write_action(message: str) -> bool:
    """True if the message expresses an intent to write (create/send/validate/...)
    on a Qonto entity, OR is a short confirmation likely to trigger a pending write."""
    if _SHORT_CONFIRM.match(message):
        return True
    return bool(_WRITE_PATTERN.search(message))


def select_model(message: str) -> str:
    lower = message.lower()
    if any(kw in lower for kw in ANALYTICAL_KEYWORDS):
        return "claude-sonnet-4-6"
    if is_write_action(message):
        return "claude-sonnet-4-6"
    return "claude-haiku-4-5-20251001"
