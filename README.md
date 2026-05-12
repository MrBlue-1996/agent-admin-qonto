# Agent Qonto

**Ton assistant Qonto, 24/7.** Un agent IA Telegram pour freelances français qui gère devis, factures, clients et mémoire business par la voix ou le texte.

> **Not affiliated with Qonto.** See [DISCLAIMER.md](DISCLAIMER.md).

---

## What it does

- **Telegram bot** : crée, modifie, envoie des devis et factures Qonto en langage naturel ("devis 1500€ HT pour ACME, prestation mars, TVA 8.5%")
- **Voice-first** : envoie un mémo vocal, l'agent transcrit (Whisper) et exécute
- **Mémoire business** : RAG par client (pgvector) — l'agent se souvient des préférences, projets, conversations passées
- **CRUD complet** : clients, produits/articles, devis, factures, paiements
- **Confirmation explicite** avant chaque écriture Qonto
- **Multi-tenant SaaS** : chaque client a son propre proxy Railway, sa clé API Qonto **ne quitte jamais son infra**

---

## Architecture

```
VPS HOSTINGER (backend central, mutualisé)
├── FastAPI
│   ├── Webhook Telegram (1 bot pour tous les clients)
│   ├── Agent Claude SDK (Haiku 90% / Sonnet 10%)
│   ├── Whisper (transcription vocale)
│   ├── RAG pgvector (mémoire business)
│   ├── Stripe (billing)
│   └── WebSocket server (cloud ↔ proxy)
├── PostgreSQL 16 + pgvector
├── Redis
└── Landing page (Nginx)

RAILWAY (1 proxy par client, ~5$/mois)
└── Proxy Qonto (FastAPI léger)
    ├── Clé API Qonto (chez le client uniquement)
    ├── WebSocket vers backend central
    └── Token partagé pour authent
```

**Pourquoi un proxy par client ?** La clé Qonto reste chez le freelance. Si notre backend est compromis, ses comptes Qonto restent isolés. C'est notre principal différentiateur sécurité.

---

## Tech stack

- **Backend** : Python 3.12, FastAPI, SQLAlchemy async, Alembic
- **DB** : PostgreSQL 16 + pgvector (vecteurs 1536d, OpenAI `text-embedding-3-small`)
- **Agent** : Anthropic Claude SDK (routage Haiku/Sonnet selon complexité)
- **Voix** : OpenAI Whisper API
- **Telegram** : `python-telegram-bot` v21+ (webhook)
- **Billing** : Stripe (checkout + subscriptions + webhooks)
- **Proxy** : FastAPI léger déployé via template Railway
- **Infra** : Docker Compose, VPS Hostinger 8GB / 2vCPU

---

## Pricing

| Plan | Prix | Usage |
|---|---|---|
| Solo | 9,90 €/mois | 50 écritures Qonto/mois + RAG |
| Pro | 19,90 €/mois | Écritures illimitées + RAG étendu + Gmail + Calendar |

Le tarif couvre le proxy Railway client, le LLM, Whisper, et l'infra mutualisée.

---

## Local dev

### Requirements

- Docker + Docker Compose
- Un compte Qonto Business avec clé API (scopes : `organization.read`, `client.*`, `product.*`, `client_invoices.*`)
- Clés : Anthropic, OpenAI (Whisper + embeddings), Stripe (test), Telegram Bot

### Setup

```bash
git clone https://github.com/yarma-tech/agent-admin-qonto.git
cd agent-admin-qonto
cp .env.example .env
# remplir les valeurs requises
docker compose up -d
```

Migrations Alembic :

```bash
docker compose exec app alembic upgrade head
```

### Tests

```bash
docker compose exec app pytest
```

CI : GitHub Actions tourne lint (Ruff) + tests (pytest avec PostgreSQL+pgvector et Redis live) sur chaque PR.

---

## Repository layout

```
src/
├── agent/        # Boucle Claude SDK + 13 tools (Qonto, RAG, Whisper)
├── billing/      # Stripe checkout, webhooks, usage tracking
├── models/       # SQLAlchemy ORM (Tenant, User, Subscription, etc.)
├── rag/          # Hybrid search (pgvector + tsvector RRF), indexer
├── telegram/     # Bot, handlers, onboarding state machine
├── websocket/    # Server cloud ↔ proxy + health checks
└── main.py       # FastAPI entry point

proxy/
└── src/          # Proxy Railway léger (routes Qonto + WS client)

alembic/versions/ # 4 migrations DB
tests/            # 25 fichiers, ~5000 lignes
landing/          # One-pager Nginx
docs/             # Specs, plans, validation interviews
```

---

## Outils annexes (legacy CLI Node.js)

Le repo embarque toujours le CLI Node.js d'origine (`src/cli.js`) et son skill Claude Code (`.claude/skills/qonto-devis-et-facture/SKILL.md`) — utile pour piloter Qonto depuis un terminal sans passer par le bot. Aucune dépendance npm, tout en built-ins (`fetch`, `fs/promises`).

```bash
node src/cli.js ping
node src/cli.js quote-create --json examples/quote-simple.json
node src/cli.js pending-payments --detailed
```

Les commandes complètes sont listées via `node src/cli.js help`. Le CLI n'est plus le produit principal mais reste fonctionnel pour debug ou usage personnel.

---

## Conventions Qonto utiles

### Format TVA

Qonto attend les taux de TVA en **fractions décimales en string** :
- `"0.085"` = 8.5% (DOM par défaut)
- `"0.2"` = 20%
- `"0"` = exonéré

Ce format s'applique partout (produits, items de devis, items de factures).

### Envoi par email

Devis et factures sont envoyés par l'**infrastructure email Qonto** — pas de SMTP à configurer côté agent. L'API Qonto ne supporte ni CC ni BCC : tous les destinataires vont dans `send_to`.

### Montants

Tous les montants monétaires sont passés en **strings** (`"1500.00"`) pour éviter les erreurs de virgule flottante.

---

## Limitations connues (Qonto API)

### `GET /v2/products/{id}` et `DELETE /v2/products/{id}` retournent 404

Reproductible sur compte Business malgré documentation correcte. Workaround : passer par l'UI web Qonto pour update/delete de produits. `product-list`, `product-find`, `product-create` continuent de marcher normalement.

### Pas de CC/BCC sur les envois

L'API `send-a-quote` et `send-a-client-invoice` n'acceptent que `send_to` (array) et `copy_to_self` (boolean). Pour multi-destinataires, tout dans `send_to`.

---

## Roadmap

### V1 — MVP (statut : ~90% codé)

Backend FastAPI, agent Telegram, RAG, billing Stripe, proxy Railway, multi-tenant. Voir [`docs/superpowers/plans/2026-04-28-agent-qonto-v1.md`](docs/superpowers/plans/2026-04-28-agent-qonto-v1.md).

**Reste avant lancement beta** : câblage onboarding Stripe→Telegram, publication template Railway, durcissement sécurité (rate limiting, hash tokens), config prod (domaine, SSL, env vars).

### V2 — Premium tier (spécifié, code 0%)

Gmail + Google Calendar via Composio + agent proactif (recap matinal, alertes deadlines). Tarif Premium : 14,90 €/mois. Voir [`docs/superpowers/specs/2026-04-30-v2-gmail-calendar-spec.md`](docs/superpowers/specs/2026-04-30-v2-gmail-calendar-spec.md).

### V2+ (envisagé)

- Dashboard web (lecture seule, exports, factures)
- Canal WhatsApp en plus de Telegram
- Whisper self-hosted (réduction coût)

---

## License

[MIT](LICENSE)
