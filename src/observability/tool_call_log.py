"""Enregistrement append-only de chaque appel d'outil dans `tool_call_logs`.

Comme `src/observability/llm_usage.py`, tout est **fire-and-forget safe** :
on ouvre sa propre session DB, on swallow les exceptions et on logue. Un échec
d'enregistrement ne doit jamais faire planter la boucle agent.

Le call site (`src/agent/loop.py`) l'utilise via `asyncio.create_task(...)` pour
ne pas attendre l'INSERT avant de rendre la réponse à l'utilisateur.
"""

from __future__ import annotations

import json
import logging
import uuid
from typing import Any

from src.db import async_session_factory
from src.models.tool_call_log import ToolCallLog

logger = logging.getLogger(__name__)


async def _insert(row: ToolCallLog) -> None:
    try:
        async with async_session_factory() as session:
            session.add(row)
            await session.commit()
    except Exception:
        logger.exception("tool_call_log: failed to insert row")


def _json_safe(value: Any) -> Any:
    """Round-trip en JSON pour garantir que la colonne JSON ne plante jamais.

    Les entrées/sorties d'outils sont déjà des structures simples, mais un objet
    inattendu (Decimal, datetime…) ferait échouer l'INSERT. `default=str` les
    rend sérialisables, et le `loads` redonne une structure native pour la
    colonne JSON.
    """
    return json.loads(json.dumps(value, default=str))


def _coerce_tenant(tenant_id: uuid.UUID | str) -> uuid.UUID | None:
    if isinstance(tenant_id, uuid.UUID):
        return tenant_id
    try:
        return uuid.UUID(str(tenant_id))
    except (ValueError, TypeError):
        logger.warning("tool_call_log: invalid tenant_id %r — storing as NULL", tenant_id)
        return None


def _build_row(
    *,
    tenant_id: uuid.UUID | str,
    tool_name: str,
    tool_use_id: str | None,
    tool_input: Any,
    result: Any,
    status: str,
    duration_ms: int,
    context: str,
) -> ToolCallLog:
    """Construit la ligne (pur, sans DB) — extrait pour être testable seul."""
    return ToolCallLog(
        tenant_id=_coerce_tenant(tenant_id),
        tool_name=tool_name,
        tool_use_id=tool_use_id,
        status=status,
        duration_ms=duration_ms,
        output_bytes=len(json.dumps(result, default=str)),
        input_json=_json_safe(tool_input),
        output_json=_json_safe(result),
        context=context,
    )


async def record_tool_call(
    *,
    tenant_id: uuid.UUID | str,
    tool_name: str,
    tool_use_id: str | None,
    tool_input: Any,
    result: Any,
    status: str,
    duration_ms: int,
    context: str = "agent_loop_tool",
) -> None:
    """Enregistre un appel d'outil (entrée + sortie complètes)."""
    try:
        row = _build_row(
            tenant_id=tenant_id,
            tool_name=tool_name,
            tool_use_id=tool_use_id,
            tool_input=tool_input,
            result=result,
            status=status,
            duration_ms=duration_ms,
            context=context,
        )
    except Exception:
        logger.exception("tool_call_log: failed to build row")
        return

    await _insert(row)
