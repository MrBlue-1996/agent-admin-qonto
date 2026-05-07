"""Model routing — Sonnet+thinking by default, Haiku for clearly read-only queries.

Sonnet is significantly more reliable than Haiku at tool-calling, so we default
to it for anything that might be an action. Haiku is reserved for messages that
clearly start with a read-only verb (liste, combien, quel, etc.), where its
speed and lower cost are valuable and tool hallucination is not a concern.
"""

import re

_READ_ONLY_PATTERN = re.compile(
    r"^\s*(liste|combien|quel|quelle|quels|quelles|montre|donne[- ]moi|"
    r"c'est quoi|qu'est-ce|où|qui|affiche|cherche|trouve|résume|"
    r"solde|balance)\b",
    re.IGNORECASE,
)

_SONNET_MODEL = "claude-sonnet-4-6"
_HAIKU_MODEL = "claude-haiku-4-5-20251001"


def select_model(message: str) -> str:
    if not message.strip() or _READ_ONLY_PATTERN.match(message):
        return _HAIKU_MODEL
    return _SONNET_MODEL
