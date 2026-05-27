"""Routes OAuth Qonto — montées sous /oauth/qonto/*.

`/oauth/qonto/start` lance l'autorisation Qonto pour un tenant connu (lien
`?tk=` envoyé au client, ou session dashboard active). `/oauth/qonto/callback`
échange le code, range les tokens chiffrés, active le tenant, ouvre une session
dashboard et notifie Telegram si lié.

Le login unifié « Se connecter avec Qonto » sans tenant connu (résolution par
qonto_subject) est volontairement différé tant que le test bout-en-bout en bac
à sable n'a pas confirmé que le jeton porte un identifiant de compte stable
(risk #1). En attendant, le login par email du dashboard reste le filet.
"""

import base64
import binascii
import json
import logging
import secrets
import uuid
from datetime import UTC, datetime, timedelta

from fastapi import APIRouter, Cookie, Depends, Request
from fastapi.responses import HTMLResponse, RedirectResponse, Response
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from src.dashboard.auth import COOKIE_NAME, SESSION_TTL, create_session, verify_session
from src.db import get_db
from src.models.qonto_oauth import QontoOAuthState
from src.models.tenant import Tenant, User
from src.qonto import oauth
from src.qonto.oauth import TokenResponse
from src.qonto.tokens import store_initial_tokens
from src.security.tokens import hash_token

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/oauth/qonto", tags=["oauth"])

# Durée de vie d'un state créé à la volée (parcours interactif court).
_STATE_TTL = timedelta(minutes=15)
# Durée de vie d'un lien « connecter » envoyé à un client (asynchrone).
_CONNECT_LINK_TTL = timedelta(days=7)


def _decode_jwt_subject(jwt_token: str) -> str | None:
    """Lit le claim `sub` d'un JWT sans vérifier la signature.

    Le jeton vient d'être reçu du endpoint token via TLS ; on s'en sert juste
    comme identifiant local stable, pas comme preuve d'autorisation.
    """
    parts = jwt_token.split(".")
    if len(parts) != 3:
        return None
    try:
        payload = parts[1] + "=" * (-len(parts[1]) % 4)
        data = json.loads(base64.urlsafe_b64decode(payload))
    except (ValueError, binascii.Error, json.JSONDecodeError):
        return None
    sub = data.get("sub")
    return str(sub) if sub else None


def _extract_subject(token: TokenResponse) -> str | None:
    raw = token.raw or {}
    id_token = raw.get("id_token")
    if isinstance(id_token, str):
        subject = _decode_jwt_subject(id_token)
        if subject:
            return subject
    return _decode_jwt_subject(token.access_token)


async def create_connect_link(db: AsyncSession, tenant_id: uuid.UUID) -> str:
    """Crée un state lié à un tenant et renvoie le token à mettre dans `?tk=`.

    Utilisé pour envoyer « Se connecter avec Qonto » à un client (Phase 6) ou
    depuis le dashboard. Le token est à usage unique et expire après 7 jours.
    """
    plaintext = secrets.token_urlsafe(32)
    db.add(
        QontoOAuthState(
            tenant_id=tenant_id,
            state_hash=hash_token(plaintext),
            expires_at=datetime.now(UTC) + _CONNECT_LINK_TTL,
        )
    )
    await db.commit()
    return plaintext


def _aware(dt: datetime) -> datetime:
    return dt if dt.tzinfo is not None else dt.replace(tzinfo=UTC)


async def _valid_state(db: AsyncSession, plaintext: str) -> QontoOAuthState | None:
    row = (
        await db.execute(select(QontoOAuthState).where(QontoOAuthState.state_hash == hash_token(plaintext)))
    ).scalar_one_or_none()
    if row is None or row.consumed_at is not None or _aware(row.expires_at) < datetime.now(UTC):
        return None
    return row


def _page(title: str, body: str, status_code: int = 200) -> HTMLResponse:
    html = (
        f"<!doctype html><meta charset='utf-8'><title>{title}</title>"
        f"<body style='font-family:system-ui;max-width:32rem;margin:4rem auto;padding:0 1rem'>"
        f"<h1>{title}</h1>{body}</body>"
    )
    return HTMLResponse(content=html, status_code=status_code)


@router.get("/start")
async def oauth_start(
    tk: str | None = None,
    session_cookie: str | None = Cookie(default=None, alias=COOKIE_NAME),
    db: AsyncSession = Depends(get_db),
) -> Response:
    """Lance l'autorisation Qonto. Le tenant vient du lien `?tk=` ou de la session."""
    if tk:
        state = await _valid_state(db, tk)
        if state is None:
            return _page("Lien expiré", "<p>Ce lien de connexion n'est plus valide. Demande-en un nouveau.</p>", 400)
        return RedirectResponse(url=oauth.build_authorize_url(tk), status_code=302)

    auth = await verify_session(db, session_cookie)
    if auth is None:
        return _page(
            "Connexion requise",
            "<p>Ouvre ton tableau de bord puis clique « Connecter Qonto », ou utilise le lien reçu.</p>",
            401,
        )
    tenant_id, _user_id = auth
    plaintext = secrets.token_urlsafe(32)
    db.add(
        QontoOAuthState(
            tenant_id=tenant_id,
            state_hash=hash_token(plaintext),
            expires_at=datetime.now(UTC) + _STATE_TTL,
        )
    )
    await db.commit()
    return RedirectResponse(url=oauth.build_authorize_url(plaintext), status_code=302)


@router.get("/callback")
async def oauth_callback(
    request: Request,
    code: str | None = None,
    state: str | None = None,
    error: str | None = None,
    db: AsyncSession = Depends(get_db),
) -> Response:
    """Retour Qonto : échange le code, range les tokens, ouvre la session."""
    if error or not code or not state:
        return _page("Connexion annulée", "<p>La connexion à Qonto n'a pas abouti. Tu peux réessayer.</p>", 400)

    state_row = await _valid_state(db, state)
    if state_row is None:
        return _page("Lien expiré", "<p>Cette demande de connexion n'est plus valide. Réessaie.</p>", 400)
    state_row.consumed_at = datetime.now(UTC)
    await db.commit()
    tenant_id = state_row.tenant_id

    try:
        token = await oauth.exchange_code(code)
    except Exception:
        logger.exception("OAuth callback: échec de l'échange du code pour tenant %s", tenant_id)
        return _page("Connexion échouée", "<p>Qonto a refusé la connexion. Réessaie dans un instant.</p>", 502)

    await store_initial_tokens(tenant_id, token, _extract_subject(token))

    tenant = (await db.execute(select(Tenant).where(Tenant.id == tenant_id))).scalar_one_or_none()
    if tenant is not None:
        tenant.onboarding_step = "active"
    user = (await db.execute(select(User).where(User.tenant_id == tenant_id))).scalars().first()

    cookie_plaintext: str | None = None
    if user is not None:
        cookie_plaintext = await create_session(db, tenant_id, user.id)
    await db.commit()

    if user is not None and user.telegram_user_id:
        try:
            from src.main import bot_app

            if bot_app is not None:
                await bot_app.bot.send_message(
                    chat_id=user.telegram_user_id,
                    text="✅ Ton compte Qonto est connecté à Gary. Tout est prêt !",
                )
        except Exception:
            logger.exception("OAuth callback: notification Telegram échouée pour tenant %s", tenant_id)

    success_body = "<p>C'est bon, ton compte Qonto est relié à Gary. Tu peux fermer cette page.</p>"
    response = _page("Qonto connecté ✅", success_body)
    if cookie_plaintext is not None:
        response.set_cookie(
            key=COOKIE_NAME,
            value=cookie_plaintext,
            max_age=int(SESSION_TTL.total_seconds()),
            httponly=True,
            secure=True,
            samesite="lax",
            path="/",
        )
    return response
