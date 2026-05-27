# Migration Qonto OAuth + suppression Railway — Plan d'implémentation

> **For agentic workers:** REQUIRED SUB-SKILL: Use `superpowers:subagent-driven-development` (recommandé) ou `superpowers:executing-plans` pour exécuter ce plan tâche par tâche. Les étapes utilisent des cases à cocher (`- [ ]`) pour le suivi. Travailler dans un worktree dédié. Lire `@superpowers:test-driven-development` avant d'écrire du code.

**Goal:** Remplacer le proxy Railway par client (qui détient la clé secrète Qonto) par une intégration **OAuth 2.0 centralisée** : le serveur FastAPI stocke des tokens OAuth chiffrés par client, appelle Qonto en direct, sert de **login unifié** du dashboard, et l'inscription devient **web-first**. Bascule **sans interruption**, Railway éteint en dernier.

**Architecture:** Une `QontoGateway` remplace `ws_manager.send_command` au format identique (`WSCommand -> WSResponse`) et route **par client** : token OAuth présent → appel Qonto direct ; sinon → repli sur le proxy WS existant. Les tokens (access 1 h, refresh 90 j **rotatif, usage unique**) sont chiffrés (Fernet) en base. Le callback OAuth fait double emploi : ranger les tokens **et** ouvrir une session dashboard. Identité ancrée sur le compte web (email + entreprise + nom/prénom), Telegram lié ensuite via deep-link.

**Tech Stack:** Python 3.14, FastAPI, SQLAlchemy 2.0 + Alembic, asyncpg/Postgres, httpx, `cryptography` (Fernet), python-telegram-bot, Stripe, pytest. Qonto Business API (prod `https://thirdparty.qonto.com/v2`, sandbox `https://thirdparty-sandbox.staging.qonto.co`), OAuth (`https://oauth.qonto.com/oauth2/{auth,token}`, sandbox `https://oauth-sandbox.staging.qonto.co`).

---

## Décisions verrouillées (ne pas relitiger)

1. Tokens OAuth **sur le serveur central**, chiffrés. Railway disparaît.
2. **Scopes non-sensibles uniquement** : `client_invoices.read`, `client_invoice.write`, `client.read`, `client.write`, `product.read`, `product.write`, `offline_access`. **Pas** `organization.read` → pas de PSD2, pas d'approbation Qonto.
3. **Le récap reste** : `qonto_pending_payments`, `/solde`, `/recap` sont bâtis sur factures + devis (non-sensibles) → **on garde tout**. Le CA du dashboard vient des factures. **On ne lit jamais de transactions ni le solde bancaire.** Rien à supprimer côté fonctionnalités.
4. Des **clients en prod ne doivent pas être coupés** → passerelle dual-path, migration douce, Railway éteint en dernier (gated).
5. **OAuth = login unifié** du dashboard (remplace le lien magique) : « Se connecter avec Qonto » crée la session ET fournit le token API.
6. **Identité web-first** : compte créé au signup (email, entreprise, **nom requis, prénom requis**, téléphone optionnel, adresse optionnelle) ; Telegram lié ensuite depuis le dashboard.
7. Connexion perdue → **on prévient le client de se reconnecter** (lien), on ne touche pas à la facturation.
8. **Hors périmètre** (chantiers séparés) : design abouti des pages signup/membership, pages riches du dashboard (paramètres/abonnement/FAQ), espace admin analytics (`adminqonto.yannick.tech`), séparation en sous-domaines (Caddy). Le **CLI Node** local (`src/*.js`) est l'outil perso de l'opérateur — **ne pas y toucher**.

---

## Prérequis manuels (à faire par le propriétaire, hors code)

Dans le portail développeur Qonto, **bac à sable puis prod** :
1. Créer une app OAuth « Gary ».
2. Redirect URI **exacte** : `https://bot.yannick.tech/oauth/qonto/callback`.
3. Scopes : les 6 non-sensibles + `offline_access`.
4. Récupérer `client_id`, `client_secret` (+ staging token en bac à sable) → renseigner les variables d'env.
5. Prod : confirmer l'activation via `cp@getqonto.atlassian.net`.

---

## Structure des fichiers

**Nouveaux :**
- `src/security/encryption.py` — chiffrement Fernet (encrypt/decrypt).
- `src/qonto/__init__.py`
- `src/qonto/config.py` — URLs/scopes par environnement (dérivés de `settings`).
- `src/qonto/api_client.py` — `api_fetch` (porté de `proxy/src/qonto_client.py`) en Bearer + réécriture endpoint.
- `src/qonto/oauth.py` — URL d'autorisation, échange de code, refresh (HTTP pur).
- `src/qonto/tokens.py` — service de cycle de vie des tokens (refresh sûr sous concurrence).
- `src/qonto/gateway.py` — `QontoGateway.send_command` (routeur dual-path) + singleton `qonto_gateway`.
- `src/qonto/routes.py` — `GET /oauth/qonto/start`, `GET /oauth/qonto/callback`.
- `src/models/qonto_oauth.py` — `QontoOAuthToken`, `QontoOAuthState`.
- Migrations Alembic : `018` (tables OAuth + champs tenant), puis `019` (drop `proxy_connections`, phase 8).
- Tests : `tests/test_encryption.py`, `tests/test_qonto_api_client.py`, `tests/test_qonto_tokens.py`, `tests/test_qonto_gateway.py`, `tests/test_oauth_routes.py`, `tests/test_web_signup.py`, `tests/test_telegram_link.py`.

**Modifiés :**
- `src/config.py` — nouvelles variables d'env + `REQUIRED_PRODUCTION_FIELDS`.
- `src/agent/tools/qonto_clients.py`, `qonto_invoices.py`, `qonto_quotes.py`, `qonto_products.py`, `qonto_reports.py`, `_library_resolver.py`, `src/dashboard/sync.py` — **swap d'import** `ws_manager`.
- `src/main.py` — inclure le routeur OAuth.
- `src/dashboard/auth.py` + `src/dashboard/routes.py:437` — réutiliser `create_session`, bouton « Se connecter avec Qonto ».
- `src/models/tenant.py` — champs `email`, `company`, `nom`, `prenom`, `telephone`, `adresse` ; `User.telegram_user_id` nullable.
- `src/billing/stripe_checkout.py` + `src/billing/webhooks.py` — metadata `tenant_id` au lieu de `telegram_user_id`.
- `src/telegram/handlers.py`, `bot.py`, `auth.py`, `onboarding.py` — deep-link `/start`, identité web-first.
- `landing/index.html` — boutons « S'inscrire » + « Se connecter avec Qonto ».
- Phase 8 : suppressions `proxy/`, `src/websocket/`, `src/monitoring/resilience.py` (parties proxy), `src/models/proxy.py`.

---

## Phase 0 — Chiffrement (livrable, dormant)

### Task 0.1 : utilitaire Fernet

**Files:** Create `src/security/encryption.py`, `tests/test_encryption.py`. Modify `pyproject.toml` (dep `cryptography`), `src/config.py` (`qonto_encryption_key: str = ""`).

- [ ] **Step 1 — Test qui échoue** : aller-retour `decrypt(encrypt(x)) == x` ; clé erronée lève ; clé vide en prod lève.
- [ ] **Step 2 — Lancer** `pytest tests/test_encryption.py -v` → FAIL (module absent).
- [ ] **Step 3 — Implémenter** `encrypt(plaintext: str) -> str` / `decrypt(token: str) -> str` via `Fernet(settings.qonto_encryption_key)`. Échec rapide si clé absente en prod.
- [ ] **Step 4 — Ajouter** `cryptography` à `pyproject.toml`, installer (`pip install -e .` ou gestionnaire du projet).
- [ ] **Step 5 — Lancer** les tests → PASS.
- [ ] **Step 6 — Commit** `feat(security): chiffrement Fernet pour secrets au repos`.

---

## Phase 1 — Client Qonto direct (livrable, dormant)

### Task 1.1 : config Qonto par environnement
**Files:** Create `src/qonto/config.py`, `src/qonto/__init__.py`. Modify `src/config.py`.
- [ ] Ajouter à `Settings` : `qonto_api_base`, `qonto_oauth_authorize_url`, `qonto_oauth_token_url`, `qonto_oauth_client_id`, `qonto_oauth_client_secret`, `qonto_oauth_redirect_uri`, `qonto_staging_token`, `qonto_oauth_scopes` (défaut = 6 scopes + `offline_access`).
- [ ] `src/qonto/config.py` expose accesseurs typés + constante `API_VERSION_PREFIX = "/v2"`.
- [ ] Commit `feat(qonto): config OAuth/API par environnement`.

### Task 1.2 : `api_fetch` en Bearer (portage)
**Files:** Create `src/qonto/api_client.py`, `tests/test_qonto_api_client.py`. Reference `proxy/src/qonto_client.py`.
- [ ] **Test qui échoue** (httpx mocké) : en-tête `Authorization: Bearer <token>` ; réécriture `/invoices` → `/client_invoices` ; base + `/v2` correctement joints ; en-tête `X-Qonto-Staging-Token` présent ssi base sandbox ; retry sur 429/5xx.
- [ ] Lancer → FAIL.
- [ ] Porter `api_fetch(access_token, method, endpoint, body, query)` et `_rewrite_endpoint` depuis le proxy, en remplaçant l'auth `slug:secret` par `Bearer`. **Garder le `/v2` exactement** (sinon 404 partout). Ne PAS porter le cas spécial `/health`.
- [ ] Lancer → PASS. Commit `feat(qonto): client API direct en Bearer (porté du proxy)`.

---

## Phase 2 — Tokens : modèle, stockage, refresh sûr (livrable, dormant) — ZONE À RISQUE

### Task 2.1 : modèles + migration 018
**Files:** Create `src/models/qonto_oauth.py`. Modify `src/models/__init__.py`, `src/models/tenant.py`. Create `alembic/versions/20260526_018_add_qonto_oauth_and_tenant_fields.py`.
- [ ] `QontoOAuthToken` : `id` uuid pk, `tenant_id` FK **unique**, `access_token_encrypted: Text`, `refresh_token_encrypted: Text`, `access_token_expires_at`, `refresh_token_expires_at`, `qonto_subject` (identifiant Qonto stable, indexé — voir risque #1), `scope`, `created_at`, `updated_at`.
- [ ] `QontoOAuthState` (calqué sur `DashboardMagicLink`) : `id`, `tenant_id` FK, `user_id` FK nullable, `state_hash` String(64) unique indexé, `expires_at`, `consumed_at` nullable, `created_at`.
- [ ] `Tenant` : ajouter `email` (String, unique, nullable le temps de la migration), `company`, `nom`, `prenom`, `telephone` nullable, `adresse` nullable. `User.telegram_user_id` → **nullable** (un tenant peut exister sans Telegram).
- [ ] Enregistrer les modèles dans `src/models/__init__.py` (`__all__`).
- [ ] Migration `018` (rev "018", down "017"), style rev-017. Downgrade propre.
- [ ] Commit `feat(models): tables OAuth Qonto + champs tenant web-first`.

### Task 2.2 : échange/refresh OAuth (HTTP pur)
**Files:** Create `src/qonto/oauth.py`.
- [ ] `build_authorize_url(state)` ; `exchange_code(code) -> TokenResponse` (POST form `grant_type=authorization_code`…) ; `refresh(refresh_token) -> TokenResponse` (POST form `grant_type=refresh_token`…). Renvoie **nouveau** access + **nouveau** refresh + `expires_in`. Sandbox : en-tête `X-Qonto-Staging-Token`.
- [ ] Tests httpx mockés : corps form-encodé exact, parsing de la réponse. Commit.

### Task 2.3 : service de cycle de vie (refresh sûr sous concurrence)
**Files:** Create `src/qonto/tokens.py`, `tests/test_qonto_tokens.py`. Modify `src/config.py` (`REQUIRED_PRODUCTION_FIELDS`).
- [ ] **Tests qui échouent** :
  - refresh d'un token expiré contre endpoint mocké → le **nouveau refresh** est persisté chiffré, l'ancien jeté.
  - **concurrence** : N appels simultanés `get_valid_access_token` sur token expiré → endpoint refresh appelé **une seule fois**, tous reçoivent le même nouveau token.
  - `invalid_grant` → renvoie `None`, ligne marquée, **pas de crash**.
  - token encore valide → **aucun** appel refresh.
- [ ] Lancer → FAIL.
- [ ] Implémenter `get_valid_access_token(tenant_id) -> str | None` : transaction DB + `SELECT ... FOR UPDATE` (`with_for_update()`) sur la ligne token **+** `asyncio.Lock` par tenant (mirroir de `WSManager._lock_for`). Marge 60 s avant expiration. Sur succès refresh : persister access+refresh+expiries chiffrés, commit. Sur échec : marquer/vider, renvoyer `None`, logguer fort. **Ne jamais logguer un token déchiffré.**
- [ ] `store_initial_tokens(tenant_id, token_response, qonto_subject)` (upsert).
- [ ] Ajouter `qonto_encryption_key`, `qonto_oauth_client_id/secret`, `qonto_oauth_redirect_uri` à `REQUIRED_PRODUCTION_FIELDS`.
- [ ] Lancer → PASS. Commit `feat(qonto): cycle de vie tokens avec refresh rotatif sûr`.

---

## Phase 3 — Passerelle dual-path + branchement (livrable ; identique pour clients proxy)

### Task 3.1 : `QontoGateway`
**Files:** Create `src/qonto/gateway.py`, `tests/test_qonto_gateway.py`.
- [ ] **Tests qui échouent** : tenant AVEC token → chemin OAuth (api_fetch mocké), proxy non appelé ; tenant SANS token → repli `ws_manager.send_command` (mocké) ; mapping d'erreur : api_fetch 404 → `WSResponse.error` contient « 404 »/« not_found » (pour `_is_qonto_not_found`) ; `/health` court-circuité à `WSResponse(status=200, ...)` pour tenants OAuth.
- [ ] Implémenter `QontoGateway.send_command(self, tenant_id, command: WSCommand) -> WSResponse` : `get_valid_access_token` ; si token → `_via_oauth` (appelle `api_client.api_fetch`, mappe succès→200/erreurs→status+error comme `proxy.execute_command`) ; sinon **import paresseux** de `ws_manager` (éviter cycle d'import) et repli. Singleton `qonto_gateway`.
- [ ] Lancer → PASS. Commit.

### Task 3.2 : swap de la couture (1 ligne par fichier)
**Files:** Modify `src/agent/tools/qonto_clients.py`, `qonto_invoices.py`, `qonto_quotes.py`, `qonto_products.py`, `qonto_reports.py`, `_library_resolver.py`, `src/dashboard/sync.py`.
- [ ] Dans chacun, remplacer `from src.websocket.server import ws_manager` par `from src.qonto.gateway import qonto_gateway as ws_manager`. **Aucune autre ligne ne change.**
- [ ] **Régression** : lancer `tests/test_qonto_*.py` et `tests/test_dashboard_sync.py` **sans modification** → doivent rester **verts** (preuve que la facturation est identique). `src/websocket/health.py` reste sur le vrai `ws_manager` (il ne ping que les tenants proxy).
- [ ] Commit `refactor(qonto): router les outils via la passerelle OAuth dual-path`.

---

## Phase 4 — OAuth = parcours web + login unifié (livrable ; opt-in)

### Task 4.1 : routes start/callback
**Files:** Create `src/qonto/routes.py`, `tests/test_oauth_routes.py`. Modify `src/main.py`. Reference `src/dashboard/auth.py` (`create_session`, cookie `gary_dashboard_session`), `src/dashboard/routes.py:140-148` (réglages cookie).
- [ ] **Tests qui échouent** : `/oauth/qonto/start?tk=…` crée un `QontoOAuthState` et redirige (302) vers l'URL d'autorisation ; `/oauth/qonto/callback` avec state valide → `exchange_code` → `store_initial_tokens` → `tenant.onboarding_step="active"` → **crée une session dashboard** (réutilise `create_session`) + cookie → notifie sur Telegram si lié → page de succès ; state expiré/rejoué/échange en erreur → page d'erreur, **pas de 500**.
- [ ] Implémenter le routeur (`APIRouter`, convention dashboard/admin). `state = secrets.token_urlsafe(32)`, hash via `src/security/tokens.py:hash_token`. **Login de retour** : identifier le tenant par `qonto_subject` (claim du token — voir risque #1).
- [ ] `app.include_router(qonto_router)` dans `src/main.py`.
- [ ] Lancer → PASS. **Test e2e manuel en bac à sable** : autoriser → callback → token + session. Commit.

### Task 4.2 : login dashboard via Qonto
**Files:** Modify `src/dashboard/routes.py:437` (page `/dashboard/login`).
- [ ] Remplacer le formulaire lien magique par un bouton « Se connecter avec Qonto » → `/oauth/qonto/start`. (Garder les routes magic-link en secours technique ; suppression possible en phase 8.)
- [ ] Test : la page login rend le bouton OAuth. Commit `feat(dashboard): login via Qonto OAuth`.

---

## Phase 5 — Identité web-first + inscription (livrable)

### Task 5.1 : inscription web minimale
**Files:** Modify `src/qonto/routes.py` (ou nouveau `src/web/signup.py`), `landing/index.html`. Create `tests/test_web_signup.py`.
- [ ] **Test qui échoue** : POST signup avec `email, company, nom, prenom` (requis) + `telephone, adresse` (optionnels) → crée un `Tenant` (sans `User` Telegram) → redirige vers Stripe Checkout. Champs requis manquants → erreur de validation.
- [ ] Implémenter l'endpoint (création tenant + lancement checkout). Ajouter les boutons « S'inscrire » / « Se connecter avec Qonto » dans `landing/index.html` (HTML statique). *(Le design abouti des pages = hors périmètre.)*
- [ ] Lancer → PASS. Commit.

### Task 5.2 : Stripe rattaché au tenant
**Files:** Modify `src/billing/stripe_checkout.py:17-53`, `src/billing/webhooks.py:45-114`.
- [ ] Tests : `create_checkout_session(tenant_id, plan)` met `tenant_id` en metadata ; webhook lit `tenant_id`, passe `onboarding_step="paid"`, déclenche le message « Se connecter avec Qonto », **ne génère plus de token proxy**.
- [ ] Implémenter (metadata `telegram_user_id` → `tenant_id`). Commit.

### Task 5.3 : Telegram secondaire (deep-link)
**Files:** Modify `src/telegram/handlers.py:57` (`handle_start`), `src/telegram/auth.py`, `src/telegram/onboarding.py`. Create `tests/test_telegram_link.py`.
- [ ] **Test qui échoue** : `/start <code>` (lu via `context.args`) relie `telegram_user_id` au `Tenant` existant ; `/start` sans code → message « inscris-toi sur le site ». `get_or_create_tenant` ne crée plus de tenant payant.
- [ ] « Connecter Telegram » (dashboard) génère un code court (jeton type magic-link) encodé dans `t.me/<bot>?start=<code>`.
- [ ] Implémenter. Mettre à jour `tests/test_onboarding.py`, `test_stripe.py`, `test_telegram_handlers.py`. Commit `feat(telegram): liaison du compte via deep-link depuis le dashboard`.

---

## Phase 6 — Migrer les clients existants (opérationnel)

- [ ] Vue admin/SQL de suivi : tenants avec ligne `qonto_oauth_tokens` vs tenants avec `ProxyConnection`.
- [ ] Envoyer à chaque client actif le lien « Se connecter avec Qonto » (state lié à son tenant). Après autorisation, la passerelle le route en OAuth automatiquement ; son Telegram déjà lié reste lié. Le proxy reste déployé pendant la fenêtre.
- [ ] **GATE pour la phase 8** : 0 tenant actif sans token OAuth.

---

## Phase 7 — Confirmer l'absence de lecture transactions/solde (rien à supprimer)

- [ ] Vérifier (grep) qu'aucun appel ne vise `/transactions` ni `/organization` (hors health proxy). **Garder** `qonto_pending_payments`, `/solde`, `/recap`, `format_pending_payments`, `format_recap`, le router `solde|balance`, et le récap dashboard (`src/dashboard/recap.py`) — tous basés factures/devis.
- [ ] Le court-circuit `/health` de la passerelle (Task 3.1) couvre le seul appel sensible côté OAuth. **RAG : rien à faire** (transactions jamais indexées).
- [ ] Aucune suppression de code. (Phase conservée comme point de contrôle explicite.)

---

## Phase 8 — Éteindre Railway (DERNIER ; GATED sur « tous migrés »)

Gate dur : phase 6 montre 0 tenant actif sans token + aucun trafic proxy depuis 1-2 semaines.

- [ ] **Déplacer** `WSCommand`/`WSResponse` de `src/websocket/protocol.py` → `src/qonto/protocol.py` ; mettre à jour les imports (8 modules + gateway + tests).
- [ ] `QontoGateway` : supprimer le repli ; sans token → `WSResponse(status=401, error="Qonto non connecté")` → l'agent affiche « reconnecte ton Qonto » (filet retenu : pas d'action sur la facturation).
- [ ] Supprimer `proxy/` (dir entier), `src/websocket/` (server.py, health.py), routes `/ws/{tenant_id}` de `src/main.py` + reset boot `proxy_connections`, `health_check_loop`.
- [ ] Supprimer les fonctions proxy de `src/monitoring/resilience.py` et le filet « panne 7 j → pause abonnement » ; retirer `ProxyConnection` (`src/models/proxy.py`, `__init__.py`, `src/billing/webhooks.py`) ; retirer `railway_template_url` de la config ; retirer le login magic-link s'il est bien remplacé.
- [ ] Migration `019` : **sauvegarde DB d'abord**, puis `op.drop_table("proxy_connections")` (downgrade recrée).
- [ ] Supprimer/réécrire `tests/test_websocket.py`, `tests/test_monitoring.py`, `proxy/tests/*`. Suite complète verte ; smoke test facturation via OAuth-only.
- [ ] Commit `chore: décommissionnement du proxy Railway`.

---

## Variables d'environnement à renseigner

`qonto_oauth_client_id`, `qonto_oauth_client_secret`, `qonto_oauth_redirect_uri` (= `https://bot.yannick.tech/oauth/qonto/callback`), `qonto_encryption_key` (générer : `python -c "from cryptography.fernet import Fernet;print(Fernet.generate_key().decode())"`), `qonto_api_base`, `qonto_oauth_authorize_url`, `qonto_oauth_token_url`, `qonto_staging_token` (bac à sable), `qonto_oauth_scopes`.

---

## Points d'attention (risques)

1. **Login de retour sans `organization.read`** : « Se connecter avec Qonto » doit retrouver le bon compte. Approche : stocker `qonto_subject` (claim du token OAuth, ex. `sub`) à la 1ʳᵉ connexion, matcher au retour. **À valider en bac à sable** ; sinon repli login assisté par email.
2. **Refresh rotatif sous concurrence** : verrou DB `FOR UPDATE` + `asyncio.Lock` par tenant ; prouvé par Task 2.3. SQLite en test : `FOR UPDATE` no-op → le verrou asyncio assure le déterminisme ; Postgres garantit le cross-process en prod.
3. **Redirect URI au caractère près** côté Qonto.
4. **Identité tenant sans User** : rendre les endpoints dashboard tolérants à `user_id` absent.
5. **Gate phase 8** : ne pas éteindre Railway avant 100 % migrés ; **backup DB** avant `drop_proxy_connections`.
6. **Bac à sable d'abord**, prod ensuite (Phases 1-4 e2e en sandbox avant de basculer l'inscription).

---

## Rappel déploiement
Le push sur `main` ne déploie **pas** le VPS (déploiement manuel : `ssh root@187.77.219.70 …`). Le proxy Railway s'auto-déploie au push tant qu'il existe (jusqu'à la phase 8).
