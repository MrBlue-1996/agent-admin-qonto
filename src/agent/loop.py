import uuid

import anthropic
from sqlalchemy.ext.asyncio import AsyncSession

from src.agent.context import build_context
from src.agent.router import select_model
from src.agent.tools.qonto_clients import (
    qonto_client_create,
    qonto_client_find,
    qonto_client_update,
)
from src.agent.tools.qonto_invoices import (
    qonto_cancel_invoice,
    qonto_create_invoice,
    qonto_finalize_invoice,
    qonto_get_invoice,
    qonto_mark_invoice_paid,
    qonto_send_invoice,
    qonto_update_invoice,
)
from src.config import settings
from src.models.conversation import ConversationMessage

TOOLS: list[dict] = [
    {
        "name": "qonto_client_find",
        "description": "Search Qonto clients by name.",
        "parameters": {
            "type": "object",
            "properties": {
                "name": {"type": "string", "description": "Client name to search for"},
            },
            "required": ["name"],
        },
    },
    {
        "name": "qonto_client_create",
        "description": "Create a new Qonto client. Requires user confirmation.",
        "parameters": {
            "type": "object",
            "properties": {
                "client_data": {
                    "type": "object",
                    "description": "Client data (name, kind, email, etc.)",
                },
            },
            "required": ["client_data"],
        },
    },
    {
        "name": "qonto_client_update",
        "description": "Update an existing Qonto client. Requires user confirmation.",
        "parameters": {
            "type": "object",
            "properties": {
                "client_id": {"type": "string", "description": "ID of the client to update"},
                "update_data": {
                    "type": "object",
                    "description": "Fields to update on the client",
                },
            },
            "required": ["client_id", "update_data"],
        },
    },
    {
        "name": "qonto_create_invoice",
        "description": "Create a new draft invoice. Requires user confirmation.",
        "parameters": {
            "type": "object",
            "properties": {
                "invoice_data": {"type": "object"},
            },
            "required": ["invoice_data"],
        },
    },
    {
        "name": "qonto_update_invoice",
        "description": "Update a draft invoice.",
        "parameters": {
            "type": "object",
            "properties": {
                "invoice_id": {"type": "string"},
                "update_data": {"type": "object"},
            },
            "required": ["invoice_id", "update_data"],
        },
    },
    {
        "name": "qonto_finalize_invoice",
        "description": "Finalize a draft invoice. IRREVERSIBLE. Requires explicit confirmation.",
        "parameters": {
            "type": "object",
            "properties": {
                "invoice_id": {"type": "string"},
            },
            "required": ["invoice_id"],
        },
    },
    {
        "name": "qonto_send_invoice",
        "description": "Send an invoice by email. Requires user confirmation.",
        "parameters": {
            "type": "object",
            "properties": {
                "invoice_id": {"type": "string"},
                "send_data": {"type": "object"},
            },
            "required": ["invoice_id", "send_data"],
        },
    },
    {
        "name": "qonto_cancel_invoice",
        "description": "Cancel a finalized invoice. IRREVERSIBLE — generates a credit note. Requires explicit confirmation.",
        "parameters": {
            "type": "object",
            "properties": {
                "invoice_id": {"type": "string"},
            },
            "required": ["invoice_id"],
        },
    },
    {
        "name": "qonto_mark_invoice_paid",
        "description": "Mark an invoice as paid.",
        "parameters": {
            "type": "object",
            "properties": {
                "invoice_id": {"type": "string"},
            },
            "required": ["invoice_id"],
        },
    },
    {
        "name": "qonto_get_invoice",
        "description": "Get a single invoice by ID.",
        "parameters": {
            "type": "object",
            "properties": {
                "invoice_id": {"type": "string"},
            },
            "required": ["invoice_id"],
        },
    },
]

_TOOL_DISPATCH: dict = {
    "qonto_client_find": qonto_client_find,
    "qonto_client_create": qonto_client_create,
    "qonto_client_update": qonto_client_update,
    "qonto_create_invoice": lambda tenant_id, **kw: qonto_create_invoice(tenant_id, kw["invoice_data"]),
    "qonto_update_invoice": lambda tenant_id, **kw: qonto_update_invoice(tenant_id, kw["invoice_id"], kw["update_data"]),
    "qonto_finalize_invoice": lambda tenant_id, **kw: qonto_finalize_invoice(tenant_id, kw["invoice_id"]),
    "qonto_send_invoice": lambda tenant_id, **kw: qonto_send_invoice(tenant_id, kw["invoice_id"], kw["send_data"]),
    "qonto_cancel_invoice": lambda tenant_id, **kw: qonto_cancel_invoice(tenant_id, kw["invoice_id"]),
    "qonto_mark_invoice_paid": lambda tenant_id, **kw: qonto_mark_invoice_paid(tenant_id, kw["invoice_id"]),
    "qonto_get_invoice": lambda tenant_id, **kw: qonto_get_invoice(tenant_id, kw["invoice_id"]),
}

_WRITE_TOOLS: set[str] = {
    "qonto_client_create",
    "qonto_client_update",
    "qonto_create_invoice",
    "qonto_update_invoice",
    "qonto_finalize_invoice",
    "qonto_send_invoice",
    "qonto_cancel_invoice",
    "qonto_mark_invoice_paid",
}


async def run_agent(session: AsyncSession, tenant_id: uuid.UUID, user_message: str) -> str:
    history = await build_context(session, tenant_id)
    model = select_model(user_message)

    client = anthropic.AsyncAnthropic(api_key=settings.anthropic_api_key)

    messages = history + [{"role": "user", "content": user_message}]

    response = await client.messages.create(
        model=model,
        max_tokens=1024,
        system=(
            "Tu es un assistant Qonto pour freelances français. Tu aides à gérer devis, factures et memos business. "
            "Réponds en français. Sois concis et professionnel."
        ),
        messages=messages,
    )

    assistant_text = response.content[0].text

    session.add(ConversationMessage(tenant_id=tenant_id, role="user", content=user_message))
    session.add(ConversationMessage(tenant_id=tenant_id, role="assistant", content=assistant_text))
    await session.commit()

    return assistant_text
