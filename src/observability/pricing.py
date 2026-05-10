"""Tarifs Anthropic / OpenAI (USD par million de tokens, sauf Whisper en USD/min).

Source : pages publiques tarifs Anthropic et OpenAI au 2026-05.
Quand Anthropic ou OpenAI bouge ses prix, c'est ici qu'on met à jour.

Les modèles inconnus (variantes de version, snapshots datés) tombent sur le
plus proche connu via `_resolve_model`. Si rien ne matche, on log un warning
et on retourne `Decimal("0")` plutôt que de planter — l'enregistrement de
l'usage ne doit jamais faire échouer un appel LLM.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from decimal import Decimal

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class Pricing:
    """USD par million de tokens, sauf cache_*=ratio appliqué à input."""

    input: float
    output: float = 0.0
    cache_write: float = 0.0
    cache_read: float = 0.0


# Anthropic — Claude 4.x family. Cache write = 1.25 × input, cache read = 0.10 × input.
_ANTHROPIC: dict[str, Pricing] = {
    "claude-opus-4-7": Pricing(input=15.0, output=75.0, cache_write=18.75, cache_read=1.50),
    "claude-opus-4-6": Pricing(input=15.0, output=75.0, cache_write=18.75, cache_read=1.50),
    "claude-opus-4-5": Pricing(input=15.0, output=75.0, cache_write=18.75, cache_read=1.50),
    "claude-sonnet-4-6": Pricing(input=3.0, output=15.0, cache_write=3.75, cache_read=0.30),
    "claude-sonnet-4-5": Pricing(input=3.0, output=15.0, cache_write=3.75, cache_read=0.30),
    "claude-haiku-4-5": Pricing(input=1.0, output=5.0, cache_write=1.25, cache_read=0.10),
}

# OpenAI — texte/embeddings (USD par million de tokens). Whisper est facturé à la minute.
_OPENAI: dict[str, Pricing] = {
    "gpt-4o-mini": Pricing(input=0.15, output=0.60),
    "gpt-4o": Pricing(input=2.50, output=10.0),
    "text-embedding-3-small": Pricing(input=0.02),
    "text-embedding-3-large": Pricing(input=0.13),
}

WHISPER_USD_PER_MINUTE = Decimal("0.006")


def _resolve_model(model: str) -> str:
    """Mappe un identifiant éventuellement daté vers une clé de tarif connue.

    Ex: 'claude-haiku-4-5-20251001' → 'claude-haiku-4-5'.
    """
    if model in _ANTHROPIC or model in _OPENAI:
        return model
    for key in _ANTHROPIC:
        if model.startswith(key):
            return key
    for key in _OPENAI:
        if model.startswith(key):
            return key
    return model


def _from_million(usd_per_million: float, tokens: int) -> Decimal:
    return (Decimal(str(usd_per_million)) * Decimal(tokens)) / Decimal("1000000")


def cost_anthropic_usd(
    model: str,
    *,
    input_tokens: int,
    output_tokens: int,
    cache_creation_input_tokens: int = 0,
    cache_read_input_tokens: int = 0,
) -> Decimal:
    key = _resolve_model(model)
    pricing = _ANTHROPIC.get(key)
    if pricing is None:
        logger.warning("pricing: unknown anthropic model %r — billing as 0", model)
        return Decimal("0")
    return (
        _from_million(pricing.input, input_tokens)
        + _from_million(pricing.output, output_tokens)
        + _from_million(pricing.cache_write, cache_creation_input_tokens)
        + _from_million(pricing.cache_read, cache_read_input_tokens)
    )


def cost_openai_text_usd(
    model: str,
    *,
    input_tokens: int,
    output_tokens: int = 0,
) -> Decimal:
    key = _resolve_model(model)
    pricing = _OPENAI.get(key)
    if pricing is None:
        logger.warning("pricing: unknown openai model %r — billing as 0", model)
        return Decimal("0")
    return _from_million(pricing.input, input_tokens) + _from_million(pricing.output, output_tokens)


def cost_whisper_usd(audio_seconds: float | Decimal) -> Decimal:
    minutes = Decimal(str(audio_seconds)) / Decimal("60")
    return WHISPER_USD_PER_MINUTE * minutes
