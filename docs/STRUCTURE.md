# Structure du projet

Carte des dossiers du **serveur central** (`src/`) et de la base de données.
Objectif : qu'un nouveau développeur sache en quelques minutes où regarder.

> Pour le *pourquoi* (décisions produit, business model, sécurité), voir
> [`ARCHITECTURE.md`](../ARCHITECTURE.md). Pour démarrer en local, voir le
> [README](../README.md).

## Les deux services du dépôt

Le dépôt contient **deux services indépendants** qui se déploient séparément :

| Service | Code | Rôle |
|---|---|---|
| **Serveur central** | `src/` + `Dockerfile` racine | FastAPI : bot Telegram, agent Claude, dashboard, billing, serveur WebSocket. Déployé sur le VPS. |
| **Proxy client** | `proxy/` | Petit service par client (Railway) qui détient la clé API Qonto et exécute les ordres reçus du serveur central. |

On ne partage **aucun code** entre `src/` et `proxy/` : le proxy reste isolé
(c'est une frontière de sécurité — la clé Qonto ne quitte jamais le client).

## Carte de `src/` (serveur central)

| Dossier | À quoi ça sert |
|---|---|
| `agent/` | Le cœur de l'agent IA. `loop.py` orchestre la conversation avec Claude ; `system_prompt.py` (le texte d'instructions) et `tool_definitions.py` (les schémas d'outils) sont isolés ; `tools/` contient l'implémentation des outils (devis, factures, clients, articles, mémoire) ; `context.py` construit le contexte par requête, `router.py` choisit le modèle (Haiku/Sonnet), `*_enrichment.py` enrichit les fiches client/entreprise. |
| `telegram/` | Le bot Telegram : `handlers.py` (réception des messages et vocaux), la machine d'onboarding, la liaison entre un compte web et un chat Telegram. |
| `dashboard/` | Le dashboard web (FastAPI). `routes.py` (tableau de bord) et `routes_account.py` (login/réglages) portent les pages, `routes_common.py` l'infra partagée ; `sync*.py` rafraîchit les copies locales (snapshots) depuis Qonto ; `kpis.py`/`admin_kpis*.py` calculent les indicateurs ; `recap*.py` produit le récap mensuel. |
| `qonto/` | La passerelle vers Qonto : OAuth direct si un jeton est disponible, sinon repli sur le proxy WebSocket du client. Contient aussi le flux OAuth, le client HTTP et l'état de migration. |
| `websocket/` | Le canal serveur central ↔ proxy client : `server.py` (gestion des connexions), `protocol.py` (format des commandes/réponses), `health.py` (vérifications de santé). |
| `rag/` | La mémoire business : embeddings, recherche hybride (pgvector + mots-clés), indexation, détection d'entités. |
| `billing/` | Stripe : création du checkout, webhooks, suivi de la consommation. |
| `web/` | L'inscription web (`POST /signup` → Stripe Checkout). |
| `email/` | L'envoi d'emails (liens magiques de connexion au dashboard). |
| `observability/` | Suivi des coûts et usages LLM (`llm_usage.py`), journal des appels d'outils (`tool_call_log.py`), tarification (`pricing.py`). |
| `monitoring/` | Résilience : suivi des pannes du proxy, mise en pause de l'abonnement après une coupure prolongée. |
| `security/` | Chiffrement au repos (Fernet) des secrets, gestion de jetons. |
| `models/` | Les modèles ORM SQLAlchemy (toutes les tables — voir le schéma plus bas). |

### Fichiers à la racine de `src/`

| Fichier | À quoi ça sert |
|---|---|
| `main.py` | Point d'entrée FastAPI : monte les routes, démarre le bot et les tâches de fond (synchro, récap, purge). |
| `config.py` | Tous les réglages, lus depuis l'environnement (Pydantic `Settings`). |
| `db.py` | Les sessions de base de données async (`async_session_factory`, `get_db`). |

## Autres dossiers du dépôt

| Dossier | À quoi ça sert |
|---|---|
| `proxy/` | Le proxy client (hors périmètre du serveur central — voir plus haut). |
| `alembic/` | Les migrations de base de données (`alembic/versions/`). |
| `dashboard-ui/` | Sources Tailwind du CSS du dashboard (compilé au build Docker). |
| `tests/` | La suite de tests (pytest). |
| `scripts/` | Scripts d'opérations ponctuelles. |
| `docs/` | Specs, plans et cette documentation. |
| `landing/` | La page d'accueil marketing (servie par Caddy). |
| `public/` | Assets statiques marketing. |
| `examples/` | Exemples de payloads JSON (hérités, à titre d'illustration). |

## Aperçu de la base de données

PostgreSQL + pgvector. Les tables, regroupées par domaine :

**Comptes & abonnements**
- `tenants` — un client (freelance) ; `users` — ses utilisateurs ; `tenant_profile` — profil enrichi ; `subscriptions` — l'abonnement Stripe.

**Connexion & sessions**
- `telegram_link_codes` — codes de liaison compte web ↔ Telegram ; `dashboard_sessions` / `dashboard_magic_links` — connexion au dashboard ; `admin_sessions` — session admin.

**Lien avec Qonto**
- `qonto_oauth_states` / `qonto_oauth_tokens` — flux et jetons OAuth (chiffrés) ; `proxy_connections` — état des proxys WebSocket des clients.

**Snapshots dashboard** (copies locales rafraîchies depuis Qonto)
- `invoice_snapshots`, `quote_snapshots`, `client_snapshots`, `dashboard_sync_state`, `dashboard_settings`, `monthly_recaps_sent`.

**Mémoire & conversations**
- `memory_embeddings` — mémoire vectorielle RAG ; `client_context` — contexte par client ; `conversation_messages` — historique de conversation.

**Observabilité**
- `llm_usage_logs` — chaque appel LLM (coût, tokens) ; `tool_call_logs` — chaque appel d'outil.

> La forme exacte de chaque table est dans `src/models/` ; l'historique des
> changements dans `alembic/versions/`.

## Où regarder pour…

- **Un nouvel outil de l'agent** → `src/agent/tools/` (implémentation) + `src/agent/tool_definitions.py` (schéma) + `src/agent/loop.py` (`_TOOL_DISPATCH`).
- **Une page du dashboard** → `src/dashboard/routes.py` ou `routes_account.py` + les templates dans `src/dashboard/templates/`.
- **Le comportement du bot** → `src/telegram/handlers.py`.
- **Un appel à l'API Qonto** → `src/qonto/gateway.py` (puis `src/websocket/` côté transport).
- **Un calcul d'indicateur** → `src/dashboard/kpis.py` (client) ou `src/dashboard/admin_kpis.py` (admin).
