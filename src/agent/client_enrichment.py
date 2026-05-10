from __future__ import annotations

import asyncio
import logging
from typing import Any

import anthropic
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from src.agent._haiku_json import format_conversation_for_extraction, parse_haiku_json
from src.config import settings
from src.models.client_context import ClientContext
from src.observability.llm_usage import record_anthropic

logger = logging.getLogger(__name__)

EXTRACTION_PROMPT = (
    "Tu es un EXTRACTEUR de facts client. Tu reçois un échange entre un user et "
    "son assistant. Identifie le client mentionné (s'il y en a un) et les facts "
    "business à son sujet (habitudes de paiement, préférences, détails projet, "
    "notes relationnelles). "
    "Tu n'es PAS l'assistant. Tu ne réponds PAS au user. Tu ne poses AUCUNE question. "
    "Tu ne fais aucun commentaire. Tu n'écris pas de prose.\n\n"
    "Réponds UNIQUEMENT avec un objet JSON brut au format "
    '{"client_name": str, "facts": {clé: valeur}}, sans markdown, sans fence ```, '
    "sans texte avant ni après. Si aucun client n'est mentionné, réponds {}."
)

_QUOTE_TOOLS = {
    "qonto_create_quote",
    "qonto_update_quote",
    "qonto_send_quote",
    "qonto_validate_quote",
}

_INVOICE_TOOLS = {
    "qonto_create_invoice",
    "qonto_update_invoice",
    "qonto_finalize_invoice",
    "qonto_send_invoice",
}

_CLIENT_TOOLS = {
    "qonto_client_create",
}

ENRICHABLE_TOOLS = _QUOTE_TOOLS | _INVOICE_TOOLS | _CLIENT_TOOLS


async def enrich_client_context_from_conversation(
    tenant_id: str,
    messages: list[dict],
    session: AsyncSession,
) -> None:
    last_exchange = messages[-2:] if len(messages) >= 2 else messages

    try:
        client = anthropic.AsyncAnthropic(api_key=settings.anthropic_api_key)
        transcript = format_conversation_for_extraction(last_exchange)
        model = "claude-haiku-4-5-20251001"
        response = await client.messages.create(
            model=model,
            max_tokens=256,
            system=EXTRACTION_PROMPT,
            messages=[
                {
                    "role": "user",
                    "content": f"Échange à analyser:\n\n{transcript}\n\nExtrais le JSON.",
                }
            ],
        )
        asyncio.create_task(
            record_anthropic(
                response, tenant_id=tenant_id, model=model, context="client_enrichment"
            )
        )
        raw = response.content[0].text if response.content else ""
    except Exception:
        logger.exception("Haiku enrichment call failed")
        return

    extracted = parse_haiku_json(raw)
    if extracted is None:
        logger.warning("Haiku returned non-JSON: %s", raw[:200])
        return

    if not extracted or "client_name" not in extracted:
        return

    client_name: str = extracted["client_name"]
    new_facts: dict = extracted.get("facts", {})
    if not client_name:
        return

    try:
        stmt = select(ClientContext).where(
            ClientContext.tenant_id == tenant_id,
            ClientContext.client_name == client_name,
        )
        result = await session.execute(stmt)
        ctx = result.scalar_one_or_none()

        if ctx is None:
            ctx = ClientContext(
                tenant_id=tenant_id,
                client_id=client_name,
                client_name=client_name,
                context_json=new_facts,
            )
            session.add(ctx)
        else:
            merged = {**(ctx.context_json or {}), **new_facts}
            ctx.context_json = merged

        await session.commit()
    except Exception:
        logger.exception("Failed to persist client context for %s", client_name)
        await session.rollback()


def _extract_client_id(tool_result: dict[str, Any]) -> str | None:
    if not isinstance(tool_result, dict):
        return None

    if "client_id" in tool_result:
        return str(tool_result["client_id"])

    for wrapper_key in ("quote", "invoice", "client"):
        nested = tool_result.get(wrapper_key)
        if isinstance(nested, dict) and "client_id" in nested:
            return str(nested["client_id"])

    if "id" in tool_result and not any(k in tool_result for k in ("quote", "invoice")):
        nested = tool_result
        if "name" in nested or "email" in nested:
            return str(nested["id"])

    return None


def _extract_quote_fact(tool_result: dict[str, Any]) -> dict[str, Any] | None:
    source = tool_result
    if "quote" in tool_result and isinstance(tool_result["quote"], dict):
        source = tool_result["quote"]

    quote_id = source.get("id")
    if not quote_id:
        return None

    fact: dict[str, Any] = {"id": str(quote_id)}
    for key in ("number", "status", "issue_date", "expiry_date", "currency"):
        if key in source:
            fact[key] = source[key]

    total = source.get("total_amount")
    if isinstance(total, dict):
        fact["amount"] = total.get("value")
    elif total is not None:
        fact["amount"] = str(total)

    return fact


def _extract_invoice_fact(tool_result: dict[str, Any]) -> dict[str, Any] | None:
    source = tool_result
    if "invoice" in tool_result and isinstance(tool_result["invoice"], dict):
        source = tool_result["invoice"]

    invoice_id = source.get("id")
    if not invoice_id:
        return None

    fact: dict[str, Any] = {"id": str(invoice_id)}
    for key in ("number", "status", "issue_date", "due_date", "currency"):
        if key in source:
            fact[key] = source[key]

    total = source.get("total_amount")
    if isinstance(total, dict):
        fact["amount"] = total.get("value")
    elif total is not None:
        fact["amount"] = str(total)

    return fact


def _extract_client_info(tool_result: dict[str, Any]) -> dict[str, Any] | None:
    source = tool_result
    if "client" in tool_result and isinstance(tool_result["client"], dict):
        source = tool_result["client"]

    info: dict[str, Any] = {}
    for key in ("name", "email", "address", "vat_number", "phone"):
        if key in source:
            info[key] = source[key]

    return info if info else None


def _merge_list_no_dupes(existing: list[dict], new_item: dict) -> list[dict]:
    item_id = new_item.get("id")
    if item_id:
        result = [item for item in existing if item.get("id") != item_id]
    else:
        result = list(existing)
    result.append(new_item)
    return result


async def enrich_client_context_from_tool(
    tenant_id: str,
    tool_name: str,
    tool_result: dict[str, Any],
    session: AsyncSession,
) -> None:
    if not isinstance(tool_result, dict) or "error" in tool_result:
        return

    client_id = _extract_client_id(tool_result)
    if not client_id:
        return

    stmt = select(ClientContext).where(
        ClientContext.tenant_id == tenant_id,
        ClientContext.client_id == client_id,
    )
    row = (await session.execute(stmt)).scalar_one_or_none()

    if row is None:
        row = ClientContext(tenant_id=tenant_id, client_id=client_id, context_json={})
        session.add(row)

    ctx = dict(row.context_json) if row.context_json else {}

    if tool_name in _QUOTE_TOOLS:
        fact = _extract_quote_fact(tool_result)
        if fact:
            ctx["quotes"] = _merge_list_no_dupes(ctx.get("quotes", []), fact)

    elif tool_name in _INVOICE_TOOLS:
        fact = _extract_invoice_fact(tool_result)
        if fact:
            ctx["invoices"] = _merge_list_no_dupes(ctx.get("invoices", []), fact)

    elif tool_name in _CLIENT_TOOLS:
        info = _extract_client_info(tool_result)
        if info:
            existing = ctx.get("client_info", {})
            existing.update(info)
            ctx["client_info"] = existing
        client_name = tool_result.get("name") or (
            tool_result.get("client", {}).get("name") if isinstance(tool_result.get("client"), dict) else None
        )
        if client_name:
            row.client_name = client_name

    row.context_json = ctx
    await session.commit()
