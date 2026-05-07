"""Model routing — Sonnet+thinking by default, Haiku for clearly read-only queries.

Sonnet is significantly more reliable than Haiku at tool-calling, so we default
to it for anything that might be an action. Haiku is reserved for messages that
clearly start with a verb pointing at the user's own Qonto data (liste, combien,
quel, montre, ...), where its speed and lower cost are valuable.

Generic question words (qui, où, donne-moi, cherche, c'est quoi, ...) are
deliberately NOT in the pattern: they can introduce company-search queries
("qui est gérant de société X", "donne-moi le SIREN de X") where Haiku is
prone to hallucinate SIRENs instead of calling qonto_client_find.
"""

import re

_READ_ONLY_PATTERN = re.compile(
    r"^\s*(liste|combien|quel|quelle|quels|quelles|montre|affiche|solde|balance)\b",
    re.IGNORECASE,
)

_SONNET_MODEL = "claude-sonnet-4-6"
_HAIKU_MODEL = "claude-haiku-4-5-20251001"


def select_model(message: str) -> str:
    if not message.strip() or _READ_ONLY_PATTERN.match(message):
        return _HAIKU_MODEL
    return _SONNET_MODEL
