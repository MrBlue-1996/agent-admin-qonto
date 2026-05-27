import asyncio
import json
import logging
import time
import uuid

import anthropic
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from src.agent.client_enrichment import (
    ENRICHABLE_TOOLS,
    enrich_client_context_from_conversation,
    enrich_client_context_from_tool,
)
from src.agent.context import build_context
from src.agent.enrichment_guard import should_enrich_client, should_enrich_tenant
from src.agent.router import select_model
from src.agent.tenant_enrichment import enrich_tenant_profile
from src.agent.tools.export import export_data
from src.agent.tools.memory import save_memo, search_memo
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
from src.agent.tools.qonto_products import qonto_product_create, qonto_product_find
from src.agent.tools.qonto_quotes import (
    qonto_create_quote,
    qonto_get_quote,
    qonto_list_quotes,
    qonto_send_quote,
    qonto_update_quote,
    qonto_validate_quote,
)
from src.agent.tools.qonto_reports import (
    qonto_list_invoices,
    qonto_pending_payments,
)
from src.config import settings
from src.models.conversation import ConversationMessage
from src.models.tenant_profile import TenantProfile
from src.observability.llm_usage import record_anthropic
from src.observability.tool_call_log import record_tool_call

SYSTEM_PROMPT = (
    "Tu es un assistant Qonto pour freelances français. "
    "Tu aides à gérer devis, factures et memos business. "
    "Réponds en français. Sois concis et professionnel.\n\n"
    "Règles:\n"
    "1. Demande confirmation avant toute action d'écriture (création, envoi, finalisation).\n"
    "2. Ne finalise jamais une facture sans confirmation explicite — c'est irréversible.\n"
    "3. Quand tu présentes un devis ou une facture, n'utilise JAMAIS de tableau markdown "
    "(|col|col| s'affiche mal dans Telegram). Utilise ce format texte plat :\n"
    "Client : <nom>\n"
    "N° devis : <numéro>\n"
    "Email : <email du client si connu>\n"
    "Projet : <intitulé si connu>\n"
    "\n"
    "* <Article 1> : xx €\n"
    "* <Article 2> : xx €\n"
    "HT : xxx €\n"
    "TVA : xxx €\n"
    "TTC : xxx €\n"
    "Les lignes Email et Projet sont optionnelles : ne les affiche que si l'info est disponible.\n"
    "4. Si l'utilisateur mentionne un client ou une entreprise par nom, utilise qonto_client_find. "
    "Cet outil cherche dans Qonto ET dans le registre public français (SIREN, SIRET, TVA, dirigeants). "
    "Les champs manquants sont automatiquement remplis dans la fiche Qonto. "
    "Ne devine jamais un SIREN ou SIRET.\n"
    "5. Avant toute action sur un client/devis/facture, résous d'abord l'ID en utilisant "
    "le tool list correspondant (qonto_client_find, qonto_list_quotes, qonto_list_invoices).\n"
    "6. Quand l'utilisateur confirme une action, exécute-la sur l'élément existant identifié "
    "— ne crée PAS un nouveau doublon.\n"
    "7. Pour partager une URL, utilise EXCLUSIVEMENT la syntaxe markdown "
    "[libellé court](https://...). Ne colle jamais une URL nue dans tes réponses — "
    "elle doit toujours être masquée derrière un libellé cliquable.\n"
    "8. L'utilisateur peut t'envoyer des messages vocaux — ils sont automatiquement transcrits et indexés en mémoire. "
    "Quand tu vois un message préfixé [Note vocale], c'est une transcription automatique. "
    "Utilise search_memo pour retrouver le contenu de notes précédentes.\n"
    "9. Tu n'annonces JAMAIS une action accomplie ('Envoyé !', 'Créé !', 'Validé !', "
    "'Finalisé !', 'Marqué payé !', 'Modifié !') sans avoir appelé l'outil correspondant "
    "dans la MÊME réponse. Si l'utilisateur a confirmé une action, ton premier réflexe "
    "est d'appeler l'outil — la réponse texte vient APRÈS, basée sur le résultat réel.\n"
    "10. INTERDICTION ABSOLUE d'inventer une contrainte technique de l'API Qonto. "
    "Tu n'as PAS le droit de refuser une action en disant 'l'API exige X', "
    "'le champ Y est obligatoire' ou 'c'est une contrainte technique' sans avoir vu, "
    "dans un tool_result précédent de la conversation courante, une erreur explicite "
    "de Qonto qui mentionne ce champ. Si l'utilisateur demande une action (ex: créer "
    "un devis), tu DOIS appeler l'outil correspondant et reporter le résultat réel. "
    "Si Qonto retourne une erreur, cite-la TEXTUELLEMENT à l'utilisateur — n'extrapole "
    "rien. Le SIREN n'est PAS requis pour créer un devis : il s'attache à la fiche "
    "client via qonto_client_update (champ `tin_number`), pas au devis.\n"
    "11. Pour créer une facture, l'IBAN émetteur (payment_methods, l'IBAN où le client paie) est "
    "rempli AUTOMATIQUEMENT à partir des factures Qonto existantes de l'utilisateur — ne demande "
    "JAMAIS l'IBAN de toi-même. Uniquement si un tool_result renvoie `needs_iban`, demande l'IBAN "
    "Qonto à l'utilisateur UNE seule fois puis relance la création. Ne dis jamais que l'IBAN "
    "« n'est pas renseigné sur le compte » — c'est faux."
)

TOOLS = [
    {
        "name": "qonto_client_find",
        "description": (
            "Cherche un client dans Qonto ET dans le registre public français "
            "(recherche-entreprises.api.gouv.fr). Retourne les infos Qonto + SIREN, SIRET, "
            "adresse, TVA et dirigeants depuis le registre public. "
            "Les champs manquants (adresse, TVA) sont automatiquement remplis dans Qonto. "
            "OBLIGATOIRE : utilise cet outil dès qu'on te demande des infos sur un client ou une entreprise. "
            "Ne devine jamais un SIREN ou SIRET."
        ),
        "input_schema": {
            "type": "object",
            "properties": {"name": {"type": "string"}},
            "required": ["name"],
        },
    },
    {
        "name": "qonto_client_create",
        "description": "Create a new Qonto client.",
        "input_schema": {
            "type": "object",
            "properties": {"client_data": {"type": "object"}},
            "required": ["client_data"],
        },
    },
    {
        "name": "qonto_client_update",
        "description": (
            "Update an existing Qonto client (email, phone, address, SIREN, name, IBAN, etc.). "
            "Use this IMMEDIATELY whenever the user provides a contact field for a client — "
            "Qonto is the single source of truth for contact data, contacts must be persisted here, "
            "not just remembered in the conversation. Adding a missing email/phone is routine and does not "
            "require user confirmation; ask only for major changes (renaming the client, changing the SIREN)."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "client_id": {"type": "string"},
                "update_data": {"type": "object"},
            },
            "required": ["client_id", "update_data"],
        },
    },
    {
        "name": "qonto_list_quotes",
        "description": "List quotes with optional filters.",
        "input_schema": {
            "type": "object",
            "properties": {
                "status": {"type": "string"},
                "client_id": {"type": "string"},
                "page": {"type": "integer"},
            },
        },
    },
    {
        "name": "qonto_create_quote",
        "description": (
            "Create a new quote. "
            "BEFORE calling: check the 'Objets récents' block in the system context. "
            "If a quote for the same client with similar amount already exists within the last 10 minutes, "
            "the user is probably confirming SEND, not re-create — call qonto_send_quote instead. "
            "Never pass a 'number' field in quote_data — Qonto auto-generates it."
        ),
        "input_schema": {
            "type": "object",
            "properties": {"quote_data": {"type": "object"}},
            "required": ["quote_data"],
        },
    },
    {
        "name": "qonto_update_quote",
        "description": "Update a draft quote.",
        "input_schema": {
            "type": "object",
            "properties": {
                "quote_id": {"type": "string"},
                "update_data": {"type": "object"},
            },
            "required": ["quote_id", "update_data"],
        },
    },
    {
        "name": "qonto_get_quote",
        "description": "Get a single quote by ID.",
        "input_schema": {
            "type": "object",
            "properties": {"quote_id": {"type": "string"}},
            "required": ["quote_id"],
        },
    },
    {
        "name": "qonto_send_quote",
        "description": (
            "Envoie un devis par email via Qonto. "
            "Seul send_to est obligatoire dans send_data ; email_title et email_body sont optionnels. "
            "Ne demande JAMAIS l'objet de l'email à l'utilisateur : si email_title n'est pas fourni, "
            "Qonto utilise un template par défaut. Si tu veux personnaliser l'objet, génère-le toi-même "
            "au format 'Devis <number> – <client.name>' à partir des données du devis."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "quote_id": {"type": "string"},
                "send_data": {
                    "type": "object",
                    "properties": {
                        "send_to": {
                            "type": "array",
                            "items": {"type": "string"},
                            "description": "Emails destinataires (au moins 1).",
                        },
                        "copy_to_self": {
                            "type": "boolean",
                            "description": "Recevoir une copie dans la boîte Qonto. Défaut true.",
                        },
                        "email_title": {
                            "type": "string",
                            "description": (
                                "Optionnel. Objet de l'email. Ne pas demander à l'utilisateur — "
                                "auto-générer 'Devis <number> – <client.name>' si tu veux le personnaliser, "
                                "sinon omettre."
                            ),
                        },
                        "email_body": {
                            "type": "string",
                            "description": "Optionnel. Corps personnalisé. Sinon Qonto utilise son template.",
                        },
                    },
                    "required": ["send_to"],
                },
            },
            "required": ["quote_id", "send_data"],
        },
    },
    {
        "name": "qonto_validate_quote",
        "description": "Validate a quote and create a draft invoice from it.",
        "input_schema": {
            "type": "object",
            "properties": {"quote_id": {"type": "string"}},
            "required": ["quote_id"],
        },
    },
    {
        "name": "qonto_list_invoices",
        "description": "List invoices with optional filters.",
        "input_schema": {
            "type": "object",
            "properties": {
                "status": {"type": "string"},
                "client_id": {"type": "string"},
                "page": {"type": "integer"},
            },
        },
    },
    {
        "name": "qonto_create_invoice",
        "description": (
            "Create a new draft invoice. "
            "BEFORE calling: check the 'Objets récents' block in the system context. "
            "If an invoice for the same client with similar amount already exists within the last 10 minutes, "
            "the user is probably confirming SEND or FINALIZE, not re-create — call qonto_send_invoice "
            "or qonto_finalize_invoice instead. "
            "Never pass a 'number' field in invoice_data — Qonto auto-generates it."
        ),
        "input_schema": {
            "type": "object",
            "properties": {"invoice_data": {"type": "object"}},
            "required": ["invoice_data"],
        },
    },
    {
        "name": "qonto_update_invoice",
        "description": "Update a draft invoice.",
        "input_schema": {
            "type": "object",
            "properties": {
                "invoice_id": {"type": "string"},
                "update_data": {"type": "object"},
            },
            "required": ["invoice_id", "update_data"],
        },
    },
    {
        "name": "qonto_get_invoice",
        "description": "Get a single invoice by ID.",
        "input_schema": {
            "type": "object",
            "properties": {"invoice_id": {"type": "string"}},
            "required": ["invoice_id"],
        },
    },
    {
        "name": "qonto_finalize_invoice",
        "description": "Finalize a draft invoice. IRREVERSIBLE.",
        "input_schema": {
            "type": "object",
            "properties": {"invoice_id": {"type": "string"}},
            "required": ["invoice_id"],
        },
    },
    {
        "name": "qonto_send_invoice",
        "description": (
            "Envoie une facture par email via Qonto. "
            "Seul send_to est obligatoire dans send_data ; email_title et email_body sont optionnels. "
            "Ne demande JAMAIS l'objet de l'email à l'utilisateur : si email_title n'est pas fourni, "
            "Qonto utilise un template par défaut. Si tu veux personnaliser l'objet, génère-le toi-même "
            "au format 'Facture <number> – <client.name>' à partir des données de la facture."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "invoice_id": {"type": "string"},
                "send_data": {
                    "type": "object",
                    "properties": {
                        "send_to": {
                            "type": "array",
                            "items": {"type": "string"},
                            "description": "Emails destinataires (au moins 1).",
                        },
                        "copy_to_self": {
                            "type": "boolean",
                            "description": "Recevoir une copie dans la boîte Qonto. Défaut true.",
                        },
                        "email_title": {
                            "type": "string",
                            "description": (
                                "Optionnel. Objet de l'email. Ne pas demander à l'utilisateur — "
                                "auto-générer 'Facture <number> – <client.name>' si tu veux le personnaliser, "
                                "sinon omettre."
                            ),
                        },
                        "email_body": {
                            "type": "string",
                            "description": "Optionnel. Corps personnalisé. Sinon Qonto utilise son template.",
                        },
                    },
                    "required": ["send_to"],
                },
            },
            "required": ["invoice_id", "send_data"],
        },
    },
    {
        "name": "qonto_cancel_invoice",
        "description": "Cancel a finalized invoice. IRREVERSIBLE — generates a credit note.",
        "input_schema": {
            "type": "object",
            "properties": {"invoice_id": {"type": "string"}},
            "required": ["invoice_id"],
        },
    },
    {
        "name": "qonto_mark_invoice_paid",
        "description": "Mark an invoice as paid.",
        "input_schema": {
            "type": "object",
            "properties": {"invoice_id": {"type": "string"}},
            "required": ["invoice_id"],
        },
    },
    {
        "name": "qonto_product_find",
        "description": (
            "Cherche un article dans la bibliothèque Qonto par titre (recherche fuzzy côté Qonto). "
            "Renvoie tous les articles dont le nom matche."
        ),
        "input_schema": {
            "type": "object",
            "properties": {"name": {"type": "string"}},
            "required": ["name"],
        },
    },
    {
        "name": "qonto_product_create",
        "description": (
            "Crée un article dans la bibliothèque Qonto, OU retourne l'article existant si "
            "un article du même titre existe déjà (vérification anti-doublon automatique côté code, "
            "comparaison normalisée sans accents et casse ignorée). "
            "La réponse contient un champ `existed: true|false` qui dit si l'article a été créé "
            "ou retrouvé. Utilise cet outil dès que tu dois ajouter un article au catalogue d'un "
            "devis/facture : il garantit qu'il n'y aura pas de doublon dans la bibliothèque."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "title": {
                    "type": "string",
                    "description": "Titre de l'article (ex: 'Étalonnage', 'Tournage', 'Cadreur').",
                },
                "unit_price_value": {
                    "type": "string",
                    "description": ("Prix unitaire HT en euros, chaîne sans symbole € (ex: '650.00', '1500')."),
                },
                "vat_rate": {
                    "type": "string",
                    "description": "Taux de TVA en décimal (ex: '0.20' pour 20%, '0.085' pour 8.5%, '0' pour exonéré).",
                },
                "product_type": {
                    "type": "string",
                    "enum": ["service", "good"],
                    "description": (
                        "'service' pour une prestation (tournage, conseil…), 'good' pour un bien matériel."
                    ),
                },
                "currency": {
                    "type": "string",
                    "description": "Devise ISO (défaut 'EUR').",
                },
                "unit": {
                    "type": "string",
                    "description": "Unité optionnelle (ex: 'day', 'hour', 'unit').",
                },
                "description": {
                    "type": "string",
                    "description": "Description longue optionnelle de l'article.",
                },
            },
            "required": ["title", "unit_price_value", "vat_rate", "product_type"],
        },
    },
    {
        "name": "qonto_pending_payments",
        "description": "Calculate total pending payments.",
        "input_schema": {"type": "object", "properties": {}},
    },
    {
        "name": "save_memo",
        "description": "Save text to tenant vector memory.",
        "input_schema": {
            "type": "object",
            "properties": {"text": {"type": "string"}},
            "required": ["text"],
        },
    },
    {
        "name": "search_memo",
        "description": "Search tenant vector memory.",
        "input_schema": {
            "type": "object",
            "properties": {"query": {"type": "string"}},
            "required": ["query"],
        },
    },
    {
        "name": "export_data",
        "description": (
            "Exporte toutes les données du tenant (memos et conversations) dans un fichier ZIP envoyé via Telegram."
        ),
        "input_schema": {"type": "object", "properties": {}},
    },
]

_TOOL_DISPATCH: dict[str, callable] = {
    "qonto_client_find": lambda tid, s, inp: qonto_client_find(tid, db=s[0], tenant_uuid=s[1], **inp),
    "qonto_client_create": lambda tid, _s, inp: qonto_client_create(tid, **inp),
    "qonto_client_update": lambda tid, _s, inp: qonto_client_update(tid, **inp),
    "qonto_list_quotes": lambda tid, _s, inp: qonto_list_quotes(tid, **inp),
    "qonto_create_quote": lambda tid, s, inp: qonto_create_quote(tid, db=s[0], tenant_uuid=s[1], **inp),
    "qonto_update_quote": lambda tid, _s, inp: qonto_update_quote(tid, **inp),
    "qonto_get_quote": lambda tid, _s, inp: qonto_get_quote(tid, **inp),
    "qonto_send_quote": lambda tid, _s, inp: qonto_send_quote(tid, **inp),
    "qonto_validate_quote": lambda tid, _s, inp: qonto_validate_quote(tid, **inp),
    "qonto_list_invoices": lambda tid, _s, inp: qonto_list_invoices(tid, **inp),
    "qonto_create_invoice": lambda tid, s, inp: qonto_create_invoice(tid, db=s[0], tenant_uuid=s[1], **inp),
    "qonto_update_invoice": lambda tid, _s, inp: qonto_update_invoice(tid, **inp),
    "qonto_get_invoice": lambda tid, _s, inp: qonto_get_invoice(tid, **inp),
    "qonto_finalize_invoice": lambda tid, _s, inp: qonto_finalize_invoice(tid, **inp),
    "qonto_send_invoice": lambda tid, _s, inp: qonto_send_invoice(tid, **inp),
    "qonto_cancel_invoice": lambda tid, _s, inp: qonto_cancel_invoice(tid, **inp),
    "qonto_mark_invoice_paid": lambda tid, _s, inp: qonto_mark_invoice_paid(tid, **inp),
    "qonto_product_find": lambda tid, _s, inp: qonto_product_find(tid, **inp),
    "qonto_product_create": lambda tid, _s, inp: qonto_product_create(tid, **inp),
    "qonto_pending_payments": lambda tid, _s, inp: qonto_pending_payments(tid, **inp),
    "save_memo": lambda _tid, s, inp: save_memo(s[0], s[1], **inp),
    "search_memo": lambda _tid, s, inp: search_memo(s[0], s[1], **inp),
    "export_data": lambda _tid, s, inp: export_data(s[1], s[0], **inp),
}

_WRITE_TOOLS = frozenset(
    {
        "qonto_client_create",
        "qonto_client_update",
        "qonto_create_quote",
        "qonto_update_quote",
        "qonto_send_quote",
        "qonto_validate_quote",
        "qonto_create_invoice",
        "qonto_update_invoice",
        "qonto_finalize_invoice",
        "qonto_send_invoice",
        "qonto_cancel_invoice",
        "qonto_mark_invoice_paid",
        "qonto_product_create",
        "save_memo",
    }
)

_MAX_TOOL_ROUNDS = 15
_TOOL_RESULT_WARN_BYTES = 50_000  # ~12.5k tokens à 4 chars/token

_PROXY_ERRORS = frozenset({"Proxy not connected", "Proxy disconnected", "Proxy timeout"})
_PROXY_MSG = (
    "Ton proxy Qonto n'est pas connecte en ce moment.\n"
    "Verifie que ton instance Railway est active et reessaie dans quelques instants."
)

_SONNET_MODEL = "claude-sonnet-4-6"
_THINKING_BUDGET_TOKENS = 4000
_MAX_TOKENS_WITH_THINKING = 8192
_MAX_TOKENS_DEFAULT = 1024


def _next_action_hint(tool_name: str, result: dict) -> dict | None:
    """Suggest the natural next-action after a successful write tool result.

    Returned hint is injected into the tool_result payload so the model sees it
    inline with its next decision — much more attended-to than a system rule.
    """
    if not isinstance(result, dict) or "error" in result:
        return None

    obj = result
    for key in ("quote", "client_invoice", "client", "product"):
        if key in obj and isinstance(obj[key], dict):
            obj = obj[key]
            break

    rid = obj.get("id")
    if not rid:
        return None

    if tool_name == "qonto_create_quote":
        return {
            "tool": "qonto_send_quote",
            "args": {"quote_id": str(rid)},
            "trigger": "if user confirms sending — do NOT call qonto_create_quote again on confirmation",
        }
    if tool_name == "qonto_create_invoice":
        return {
            "tool": "qonto_send_invoice or qonto_finalize_invoice",
            "args": {"invoice_id": str(rid)},
            "trigger": (
                "if user confirms sending or finalizing — do NOT call qonto_create_invoice again on confirmation"
            ),
        }
    if tool_name == "qonto_finalize_invoice":
        return {
            "tool": "qonto_send_invoice",
            "args": {"invoice_id": str(rid)},
            "trigger": "if user wants to send the finalized invoice",
        }
    if tool_name == "qonto_validate_quote":
        invoice = result.get("invoice", {}) if isinstance(result, dict) else {}
        invoice_id = None
        if isinstance(invoice, dict):
            invoice_id = invoice.get("id") or invoice.get("client_invoice", {}).get("id")
        if invoice_id:
            return {
                "tool": "qonto_finalize_invoice",
                "args": {"invoice_id": str(invoice_id)},
                "trigger": "if user wants to finalize the new invoice (irreversible — confirm first)",
            }
    if tool_name == "qonto_client_create":
        return {
            "tool": "qonto_create_quote or qonto_create_invoice",
            "args": {"client_id": str(rid)},
            "trigger": "if user wanted a quote/invoice for this newly-created client",
        }
    return None


_QUOTE_TOOLS_FOR_URL = frozenset(
    {
        "qonto_create_quote",
        "qonto_update_quote",
        "qonto_send_quote",
        "qonto_validate_quote",
    }
)

_INVOICE_TOOLS_FOR_URL = frozenset(
    {
        "qonto_create_invoice",
        "qonto_update_invoice",
        "qonto_finalize_invoice",
        "qonto_send_invoice",
        "qonto_cancel_invoice",
        "qonto_mark_invoice_paid",
    }
)


def _extract_ref(tool_name: str, result: dict | list | str) -> str | None:
    """Build a persistent ref tag from a write-tool result.

    Includes a viewable URL when the Qonto API returned one (quotes/invoices),
    so the Telegram layer can render it as a CTA button.
    """
    if not isinstance(result, dict):
        return None

    obj = result
    for key in ("quote", "client_invoice", "client", "product"):
        if key in obj:
            obj = obj[key]
            break

    rid = obj.get("id")
    if not rid:
        return None

    number = obj.get("number") or obj.get("reference")

    url: str | None = None
    if tool_name in _QUOTE_TOOLS_FOR_URL:
        url = obj.get("quote_url") or obj.get("pdf_url")
    elif tool_name in _INVOICE_TOOLS_FOR_URL:
        url = obj.get("invoice_url") or obj.get("pdf_url")

    parts = [f"id={rid}"]
    if number:
        parts.append(f"number={number}")
    if url:
        parts.append(f"url={url}")
    return f"[ref:{tool_name} " + ", ".join(parts) + "]"


logger = logging.getLogger(__name__)


def _maybe_enrich(tenant_id: str, tool_name: str, result: dict, session: AsyncSession) -> None:
    if tool_name in ENRICHABLE_TOOLS and isinstance(result, dict) and "error" not in result:
        task = asyncio.create_task(enrich_client_context_from_tool(tenant_id, tool_name, result, session))
        task.add_done_callback(_log_enrichment_error)


def _log_enrichment_error(task: asyncio.Task) -> None:
    if task.exception():
        logger.warning("client_context enrichment failed: %s", task.exception())


async def _track_proxy_failure(tenant_id: uuid.UUID) -> None:
    """Increment proxy failure counter so the health-check notification fires sooner."""
    try:
        from src.db import get_db
        from src.monitoring.resilience import process_health_check_failure

        async for session in get_db():
            await process_health_check_failure(session, tenant_id)
            break
    except Exception:
        logger.warning("Failed to track proxy failure for tenant %s", tenant_id)


def _build_system_blocks(profile_text: str | None, dynamic_text: str) -> list[dict]:
    """Build the system field as 3 blocks with two cache breakpoints.

    1. SYSTEM_PROMPT — identical across tenants → highest cache hit rate.
    2. profile_text — per-tenant but stable across the day → second breakpoint
       so SYSTEM_PROMPT stays cached even when the profile differs.
    3. dynamic_text — refs + RAG hits, varies per request → uncached.
    """
    blocks: list[dict] = [
        {"type": "text", "text": SYSTEM_PROMPT, "cache_control": {"type": "ephemeral"}},
    ]
    if profile_text:
        blocks.append({"type": "text", "text": profile_text, "cache_control": {"type": "ephemeral"}})
    if dynamic_text:
        blocks.append({"type": "text", "text": dynamic_text})
    return blocks


def _build_tools_with_cache() -> list[dict]:
    """Mark the last tool with cache_control so the full tools array is a cache breakpoint."""
    if not TOOLS:
        return TOOLS
    return [*TOOLS[:-1], {**TOOLS[-1], "cache_control": {"type": "ephemeral"}}]


_TOOLS_CACHED = _build_tools_with_cache()


def _with_message_cache_breakpoint(messages: list[dict]) -> list[dict]:
    """Mark the last block of the last message with ephemeral cache_control.

    Lets Anthropic cache the full conversational prefix (system + tools +
    history + tool_results). Without this, massive tool_results (e.g. 300k
    tokens from qonto_client_find) are rebilled full price on every agent
    turn instead of being read from cache.

    Returns a shallow copy — does not mutate the input.
    """
    if not messages:
        return messages

    last = messages[-1]
    content = last["content"]

    if isinstance(content, str):
        new_content: list = [{"type": "text", "text": content, "cache_control": {"type": "ephemeral"}}]
    elif isinstance(content, list) and content and isinstance(content[-1], dict):
        new_content = [*content[:-1], {**content[-1], "cache_control": {"type": "ephemeral"}}]
    else:
        return messages

    return [*messages[:-1], {**last, "content": new_content}]


def _build_create_kwargs(
    *,
    model: str,
    system_blocks: list[dict],
    messages: list[dict],
    want_thinking: bool,
) -> dict:
    kwargs: dict = {
        "model": model,
        "system": system_blocks,
        "tools": _TOOLS_CACHED,
        "messages": _with_message_cache_breakpoint(messages),
    }
    if want_thinking:
        kwargs["thinking"] = {"type": "enabled", "budget_tokens": _THINKING_BUDGET_TOKENS}
        kwargs["max_tokens"] = _MAX_TOKENS_WITH_THINKING
    else:
        kwargs["max_tokens"] = _MAX_TOKENS_DEFAULT
    return kwargs


async def run_agent(session: AsyncSession, tenant_id: uuid.UUID, user_message: str) -> str:
    profile_text, dynamic_text, history = await build_context(session, tenant_id)
    model = select_model(user_message)
    want_thinking = model == _SONNET_MODEL

    client = anthropic.AsyncAnthropic(api_key=settings.anthropic_api_key)

    system_blocks = _build_system_blocks(profile_text, dynamic_text)
    messages = history + [{"role": "user", "content": user_message}]

    response = await client.messages.create(
        **_build_create_kwargs(
            model=model,
            system_blocks=system_blocks,
            messages=messages,
            want_thinking=want_thinking,
        )
    )
    asyncio.create_task(record_anthropic(response, tenant_id=tenant_id, model=model, context="agent_loop"))

    refs: list[str] = []

    for _ in range(_MAX_TOOL_ROUNDS):
        if response.stop_reason != "tool_use":
            break

        tool_blocks = [b for b in response.content if b.type == "tool_use"]
        if not tool_blocks:
            break

        messages.append({"role": "assistant", "content": response.content})

        tool_results = []
        for block in tool_blocks:
            t0 = time.perf_counter()
            dispatcher = _TOOL_DISPATCH.get(block.name)
            if dispatcher is None:
                result = {"error": f"Unknown tool: {block.name}"}
                status = "unknown_tool"
            else:
                try:
                    result = await dispatcher(
                        str(tenant_id),
                        (session, tenant_id),
                        block.input,
                    )
                    status = "error" if isinstance(result, dict) and result.get("error") else "ok"
                except Exception as exc:
                    logger.exception("Tool %s failed", block.name)
                    result = {"error": str(exc)}
                    status = "error"

            duration_ms = int((time.perf_counter() - t0) * 1000)
            logger.info(
                "tool_call tenant=%s tool=%s status=%s ms=%d",
                tenant_id,
                block.name,
                status,
                duration_ms,
            )
            asyncio.create_task(
                record_tool_call(
                    tenant_id=tenant_id,
                    tool_name=block.name,
                    tool_use_id=block.id,
                    tool_input=block.input,
                    result=result,
                    status=status,
                    duration_ms=duration_ms,
                )
            )

            if isinstance(result, dict) and result.get("error") in _PROXY_ERRORS:
                asyncio.create_task(_track_proxy_failure(tenant_id))
                session.add(ConversationMessage(tenant_id=tenant_id, role="user", content=user_message))
                session.add(ConversationMessage(tenant_id=tenant_id, role="assistant", content=_PROXY_MSG))
                await session.commit()
                return _PROXY_MSG

            if block.name in _WRITE_TOOLS:
                ref = _extract_ref(block.name, result)
                if ref:
                    refs.append(ref)
                hint = _next_action_hint(block.name, result)
                if hint and isinstance(result, dict):
                    result = {**result, "_next_action": hint}

            _maybe_enrich(str(tenant_id), block.name, result, session)

            content_json = json.dumps(result, default=str)
            if len(content_json) > _TOOL_RESULT_WARN_BYTES:
                logger.warning(
                    "Large tool_result tenant=%s tool=%s bytes=%d — check projection",
                    tenant_id,
                    block.name,
                    len(content_json),
                )
            tool_results.append(
                {
                    "type": "tool_result",
                    "tool_use_id": block.id,
                    "content": content_json,
                }
            )

        messages.append({"role": "user", "content": tool_results})

        response = await client.messages.create(
            **_build_create_kwargs(
                model=model,
                system_blocks=system_blocks,
                messages=messages,
                want_thinking=want_thinking,
            )
        )
        asyncio.create_task(record_anthropic(response, tenant_id=tenant_id, model=model, context="agent_loop_tool"))

    assistant_text = ""
    for block in response.content:
        if hasattr(block, "text"):
            assistant_text += block.text

    if refs:
        assistant_text += "\n" + " ".join(refs)

    session.add(ConversationMessage(tenant_id=tenant_id, role="user", content=user_message))
    session.add(ConversationMessage(tenant_id=tenant_id, role="assistant", content=assistant_text))
    await session.commit()

    result = await session.execute(select(TenantProfile).where(TenantProfile.tenant_id == tenant_id))
    profile = result.scalar_one_or_none()
    current_profile = profile.profile_json if profile else None

    last_exchange = [
        {"role": "user", "content": user_message},
        {"role": "assistant", "content": assistant_text},
    ]
    if should_enrich_tenant(user_message):
        asyncio.create_task(enrich_tenant_profile(tenant_id, last_exchange, current_profile, session))
    if should_enrich_client(user_message):
        asyncio.create_task(enrich_client_context_from_conversation(tenant_id, messages, session))

    return assistant_text
