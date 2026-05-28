"""Agent tools for the full invoice lifecycle via WebSocket proxy."""

import logging
import uuid
from datetime import date, timedelta

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from src.agent.tools._library_resolver import resolve_items_to_library
from src.dashboard.sync import fire_and_forget_sync_invoice
from src.models.tenant_profile import TenantProfile
from src.qonto.gateway import qonto_gateway as ws_manager
from src.websocket.protocol import WSCommand

logger = logging.getLogger(__name__)


def _extract_invoice_id(response_data: dict | None) -> str | None:
    """Extrait l'ID de la facture depuis le payload renvoyé par Qonto.
    Qonto wrappe la facture dans `client_invoice` pour les créations/mises à jour.
    """
    if not response_data:
        return None
    invoice = response_data.get("client_invoice") if isinstance(response_data, dict) else None
    if isinstance(invoice, dict):
        invoice_id = invoice.get("id")
        if invoice_id:
            return str(invoice_id)
    return None


_PROFILE_PM_KEY = "payment_method"


def _first_payment_method(payment_methods: object) -> dict | None:
    """Première entrée `payment_methods` portant un IBAN non vide (liste ou objet)."""
    if isinstance(payment_methods, dict):
        return payment_methods if payment_methods.get("iban") else None
    if isinstance(payment_methods, list):
        for pm in payment_methods:
            if isinstance(pm, dict) and pm.get("iban"):
                return pm
    return None


def _slim_payment_method(pm: dict) -> dict:
    """Forme attendue par Qonto pour `payment_methods` à la création : un objet {iban}.

    `beneficiary_name` n'existe qu'en RÉPONSE (absent du schéma de requête) : on ne
    l'envoie pas, sous peine d'un body invalide.
    """
    return {"iban": str(pm["iban"])}


def _coerce_unit_price(item: dict) -> tuple[str, str] | None:
    """Extrait (value, currency) d'un item, tolérant aux formats produits par le LLM.

    Gère `unit_price` (objet {value, currency} ou scalaire) ET la forme à plat
    `unit_price_value` (+ `currency`). Retourne None si aucun prix n'est fourni.
    """
    raw = item.get("unit_price")
    if isinstance(raw, dict) and raw.get("value") is not None:
        return str(raw["value"]), str(raw.get("currency") or "EUR")
    if raw is not None and not isinstance(raw, dict):
        return str(raw), str(item.get("currency") or "EUR")
    flat = item.get("unit_price_value")
    if flat is not None:
        return str(flat), str(item.get("currency") or "EUR")
    return None


def _normalize_invoice_items(invoice_data: dict) -> None:
    """Met les items au format strict attendu par Qonto (modifie in-place).

    Qonto renvoie 422 si `quantity` est numérique ou si le prix est passé à plat
    (`unit_price_value`) au lieu de `unit_price: {value, currency}`. On normalise
    pour éviter les allers-retours d'erreurs côté agent.
    """
    items = invoice_data.get("items")
    if not isinstance(items, list):
        return
    for item in items:
        if not isinstance(item, dict):
            continue
        if item.get("quantity") is not None:
            item["quantity"] = str(item["quantity"])
        price = _coerce_unit_price(item)
        if price is not None:
            item.pop("unit_price_value", None)
            item["unit_price"] = {"value": price[0], "currency": price[1]}
        if item.get("vat_rate") is not None:
            item["vat_rate"] = str(item["vat_rate"])


def _apply_invoice_defaults(invoice_data: dict) -> None:
    """Renseigne les champs obligatoires côté Qonto s'ils manquent (modifie in-place).

    Qonto exige `issue_date`, `due_date` et `currency` à la création ; le LLM les
    omet souvent. Échéance par défaut : 30 jours après l'émission. La facture étant
    un brouillon, l'utilisateur peut ajuster ensuite.
    """
    issue = invoice_data.get("issue_date")
    if not issue:
        issue = date.today().isoformat()
        invoice_data["issue_date"] = issue
    if not invoice_data.get("due_date"):
        try:
            base = date.fromisoformat(str(issue))
        except ValueError:
            base = date.today()
        invoice_data["due_date"] = (base + timedelta(days=30)).isoformat()
    invoice_data.setdefault("currency", "EUR")


def _client_patch_for_invoice_error(error: str) -> dict:
    """PATCH client à appliquer si la facture échoue faute de `currency`/`locale`.

    Qonto fait hériter la devise et la langue de la facture depuis le CLIENT ; si
    le client n'a pas ces champs, la création renvoie une erreur `required` les
    citant. On ne pose QUE les champs effectivement signalés manquants (pas
    d'écrasement d'une devise/langue déjà définie sur le client). Renvoie {} si
    l'erreur n'a rien à voir.
    """
    e = str(error).lower()
    patch: dict = {}
    if "currency" in e:
        patch["currency"] = "EUR"
    if "locale" in e:
        patch["locale"] = "fr"
    return patch


async def _get_stored_payment_method(db: AsyncSession, tenant_uuid: uuid.UUID) -> dict | None:
    """IBAN émetteur déjà mémorisé dans le profil du tenant, le cas échéant."""
    try:
        row = await db.execute(select(TenantProfile).where(TenantProfile.tenant_id == tenant_uuid))
        profile = row.scalar_one_or_none()
    except Exception:
        logger.exception("read tenant_profile failed for tenant=%s", tenant_uuid)
        return None
    data = profile.profile_json if profile else None
    if isinstance(data, dict):
        pm = data.get(_PROFILE_PM_KEY)
        if isinstance(pm, dict) and pm.get("iban"):
            return _slim_payment_method(pm)
    return None


async def _cache_payment_method(db: AsyncSession, tenant_uuid: uuid.UUID, pm: dict) -> None:
    """Mémorise l'IBAN émetteur dans le profil (best-effort, ne bloque jamais la facture)."""
    try:
        row = await db.execute(select(TenantProfile).where(TenantProfile.tenant_id == tenant_uuid))
        profile = row.scalar_one_or_none()
        if profile is None:
            profile = TenantProfile(tenant_id=tenant_uuid, profile_json={})
            db.add(profile)
        data = dict(profile.profile_json) if isinstance(profile.profile_json, dict) else {}
        data[_PROFILE_PM_KEY] = _slim_payment_method(pm)
        profile.profile_json = data
        await db.commit()
    except Exception:
        logger.exception("cache IBAN to tenant_profile failed for tenant=%s", tenant_uuid)


async def _harvest_payment_method(tenant_id: str) -> dict | None:
    """Récupère l'IBAN émetteur depuis une facture existante du compte.

    `GET /invoices` (mappé sur /v2/client_invoices) renvoie `payment_methods`
    avec l'IBAN — accessible avec le scope `client_invoices.read`, sans
    `organization.read`. Repli sur le détail d'une facture si la liste n'inclut
    pas `payment_methods`. Retourne None si aucune facture exploitable.
    """
    listing = await ws_manager.send_command(
        tenant_id,
        WSCommand(id=str(uuid.uuid4()), method="GET", endpoint="/invoices", query={"per_page": "100", "page": "1"}),
    )
    if listing.error:
        logger.info("harvest IBAN: list invoices failed for tenant=%s: %s", tenant_id, listing.error)
        return None
    data = listing.data or {}
    invoices = data.get("client_invoices") or data.get("invoices") or []
    if not isinstance(invoices, list) or not invoices:
        return None
    for invoice in invoices:
        if isinstance(invoice, dict):
            pm = _first_payment_method(invoice.get("payment_methods"))
            if pm:
                return _slim_payment_method(pm)
    # La liste peut omettre payment_methods : on lit le détail d'une facture.
    first = next((inv for inv in invoices if isinstance(inv, dict) and inv.get("id")), None)
    if first:
        detail = await ws_manager.send_command(
            tenant_id,
            WSCommand(id=str(uuid.uuid4()), method="GET", endpoint=f"/invoices/{first['id']}"),
        )
        if not detail.error:
            inv = detail.data or {}
            inv = inv.get("client_invoice") if isinstance(inv, dict) and "client_invoice" in inv else inv
            pm = _first_payment_method(inv.get("payment_methods") if isinstance(inv, dict) else None)
            if pm:
                return _slim_payment_method(pm)
    return None


async def _resolve_payment_methods(tenant_id: str, db: AsyncSession, tenant_uuid: uuid.UUID) -> dict | None:
    """IBAN émetteur pour `payment_methods` : profil mémorisé, puis facture existante.

    Retourne `{iban, beneficiary_name?}` (un OBJET — c'est la forme attendue par
    Qonto à la création), ou None si introuvable (→ demander l'IBAN une seule fois
    à l'utilisateur). N'utilise jamais `organization.read`.
    """
    stored = await _get_stored_payment_method(db, tenant_uuid)
    if stored:
        return stored
    harvested = await _harvest_payment_method(tenant_id)
    if harvested:
        await _cache_payment_method(db, tenant_uuid, harvested)
        return harvested
    return None


_ASK_IBAN_INSTRUCTION = (
    "Pour créer la facture, Qonto a besoin de l'IBAN sur lequel le client paiera — c'est "
    "l'IBAN du compte Qonto de l'utilisateur, qui apparaîtra sur la facture. Je ne l'ai pas "
    "encore en mémoire et aucune facture existante ne permet de le retrouver. Demande UNE SEULE "
    'FOIS son IBAN Qonto à l\'utilisateur, puis rappelle qonto_create_invoice avec payment_methods='
    '{"iban": "<IBAN>"} (un objet) — il sera mémorisé pour les prochaines factures. Ne dis PAS que l\'IBAN '
    "« n'est pas renseigné sur son compte » : il s'agit seulement de me le communiquer une fois."
)


async def qonto_create_invoice(
    tenant_id: str,
    invoice_data: dict,
    db: AsyncSession | None = None,
    tenant_uuid: uuid.UUID | None = None,
) -> dict:
    """Create a new draft invoice. Write operation — requires confirmation.

    invoice_data: client_id, issue_date, due_date, currency, items
    Items: [{title, quantity, unit_price: {value, currency}, vat_rate}]
    Amounts as strings. VAT as decimal string ("0.20" = 20%).
    Status defaults to "draft".
    Number is auto-generated by Qonto and returned in the response.

    `payment_methods` (l'IBAN émetteur, obligatoire côté Qonto) est résolu
    automatiquement : profil mémorisé, sinon facture existante. Le tool ne
    renvoie `needs_iban` que si aucune source n'existe — l'agent demande alors
    l'IBAN une seule fois.

    Avant le POST, les items sont normalisés (quantity en string, unit_price en
    objet) et chaque item sans `product_id` est attaché à la bibliothèque Qonto.
    """
    _normalize_invoice_items(invoice_data)

    if isinstance(invoice_data.get("items"), list):
        try:
            await resolve_items_to_library(tenant_id, invoice_data["items"])
        except Exception:
            logger.exception(
                "library resolver failed for tenant=%s — invoice will be POSTed as-is",
                tenant_id,
            )

    provided_pm = _first_payment_method(invoice_data.get("payment_methods"))
    if provided_pm is not None:
        # Qonto attend un OBJET (pas un tableau) pour payment_methods à la création.
        invoice_data["payment_methods"] = _slim_payment_method(provided_pm)
    elif db is not None and tenant_uuid is not None:
        resolved = await _resolve_payment_methods(tenant_id, db, tenant_uuid)
        if resolved:
            invoice_data["payment_methods"] = resolved
        else:
            return {"needs_iban": True, "instruction": _ASK_IBAN_INSTRUCTION}

    _apply_invoice_defaults(invoice_data)
    invoice_data.setdefault("status", "draft")

    response = await ws_manager.send_command(
        tenant_id,
        WSCommand(id=str(uuid.uuid4()), method="POST", endpoint="/invoices", body=invoice_data),
    )
    # La facture hérite devise/langue du CLIENT. Si le client n'a pas currency/locale,
    # Qonto refuse : on les pose sur le client puis on réessaie une fois.
    client_id = invoice_data.get("client_id")
    if response.error and client_id:
        patch = _client_patch_for_invoice_error(response.error)
        if patch:
            await ws_manager.send_command(
                tenant_id,
                WSCommand(id=str(uuid.uuid4()), method="PATCH", endpoint=f"/clients/{client_id}", body=patch),
            )
            response = await ws_manager.send_command(
                tenant_id,
                WSCommand(id=str(uuid.uuid4()), method="POST", endpoint="/invoices", body=invoice_data),
            )
    if response.error:
        return {"error": response.error}
    fire_and_forget_sync_invoice(tenant_id, _extract_invoice_id(response.data))
    return response.data


async def qonto_update_invoice(tenant_id: str, invoice_id: str, update_data: dict) -> dict:
    """Update a draft invoice. Only works on draft status.

    Refuses modification of finalized invoices.
    Si `update_data` contient des `items`, ceux-ci passent par le resolver.
    """
    if isinstance(update_data.get("items"), list):
        try:
            await resolve_items_to_library(tenant_id, update_data["items"])
        except Exception:
            logger.exception(
                "library resolver failed for tenant=%s invoice_id=%s — patch as-is",
                tenant_id,
                invoice_id,
            )

    command = WSCommand(
        id=str(uuid.uuid4()),
        method="PUT",
        endpoint=f"/invoices/{invoice_id}",
        body=update_data,
    )
    response = await ws_manager.send_command(tenant_id, command)
    if response.error:
        return {"error": response.error}
    fire_and_forget_sync_invoice(tenant_id, invoice_id)
    return response.data


async def qonto_finalize_invoice(tenant_id: str, invoice_id: str) -> dict:
    """Finalize a draft invoice. IRREVERSIBLE — once finalized, cannot be modified.

    Write operation — requires explicit confirmation with warning.
    """
    command = WSCommand(
        id=str(uuid.uuid4()),
        method="POST",
        endpoint=f"/invoices/{invoice_id}/finalize",
    )
    response = await ws_manager.send_command(tenant_id, command)
    if response.error:
        return {"error": response.error}
    fire_and_forget_sync_invoice(tenant_id, invoice_id)
    return response.data


async def qonto_send_invoice(tenant_id: str, invoice_id: str, send_data: dict) -> dict:
    """Send an invoice by email via Qonto.

    send_data:
      - send_to: [email]            (required, non-empty array)
      - copy_to_self: bool          (optional, default True)
      - email_title: str            (optional — Qonto template used if absent)
      - email_body: str             (optional — Qonto template used if absent)

    The agent must NEVER ask the user for email_title; if it wants to
    personalize, it generates 'Facture <number> – <client>' from invoice data.
    Write operation — requires confirmation.
    """
    command = WSCommand(
        id=str(uuid.uuid4()),
        method="POST",
        endpoint=f"/invoices/{invoice_id}/send",
        body=send_data,
    )
    response = await ws_manager.send_command(tenant_id, command)
    if response.error:
        return {"error": response.error}
    fire_and_forget_sync_invoice(tenant_id, invoice_id)
    return response.data


async def qonto_get_invoice(tenant_id: str, invoice_id: str) -> dict:
    """Get a single invoice. Read-only."""
    command = WSCommand(
        id=str(uuid.uuid4()),
        method="GET",
        endpoint=f"/invoices/{invoice_id}",
    )
    response = await ws_manager.send_command(tenant_id, command)
    if response.error:
        return {"error": response.error}
    return response.data


async def qonto_mark_invoice_paid(tenant_id: str, invoice_id: str) -> dict:
    """Mark an invoice as paid. Write operation — requires confirmation."""
    command = WSCommand(
        id=str(uuid.uuid4()),
        method="POST",
        endpoint=f"/invoices/{invoice_id}/mark_paid",
    )
    response = await ws_manager.send_command(tenant_id, command)
    if response.error:
        return {"error": response.error}
    fire_and_forget_sync_invoice(tenant_id, invoice_id)
    return response.data


async def qonto_cancel_invoice(tenant_id: str, invoice_id: str) -> dict:
    """Cancel a finalized invoice. IRREVERSIBLE — generates a credit note.

    Only works on finalized invoices. Draft invoices cannot be cancelled.
    Write operation — requires explicit confirmation with warning.
    """
    command = WSCommand(
        id=str(uuid.uuid4()),
        method="POST",
        endpoint=f"/invoices/{invoice_id}/cancel",
    )
    response = await ws_manager.send_command(tenant_id, command)
    if response.error:
        return {"error": response.error}
    fire_and_forget_sync_invoice(tenant_id, invoice_id)
    return response.data
