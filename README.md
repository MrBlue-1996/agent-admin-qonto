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
│   ├── Agent Claude — SDK Anthropic + boucle d'outils maison (Haiku 90% / Sonnet 10%)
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
- **Agent** : SDK Anthropic (Client SDK) + boucle d'outils maison dans `src/agent/loop.py` (routage Haiku/Sonnet selon complexité)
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

## Démarrer en local (5 étapes)

**Prérequis** : Docker + Docker Compose. Des clés API (Anthropic, OpenAI pour Whisper + embeddings, Stripe en test, bot Telegram) et un accès Qonto (OAuth ou clé API Business). Toutes les valeurs attendues sont listées dans `.env.example`.

1. **Cloner le dépôt**
   ```bash
   git clone https://github.com/yarma-tech/agent-admin-qonto.git
   cd agent-admin-qonto
   ```
2. **Configurer l'environnement** — copier le modèle puis remplir les clés
   ```bash
   cp .env.example .env
   ```
3. **Lancer la stack** (Postgres + pgvector, Redis, app)
   ```bash
   docker compose up -d
   ```
4. **Créer les tables** (migrations Alembic)
   ```bash
   docker compose exec app alembic upgrade head
   ```
5. **Vérifier que ça tourne** — les trois services doivent être `Up` et l'app démarrée sans erreur
   ```bash
   docker compose ps
   docker compose logs app
   ```

### Tests

```bash
docker compose exec app pytest
```

CI : GitHub Actions lance le lint (Ruff) puis les tests (pytest avec PostgreSQL+pgvector et Redis live) sur chaque PR. **Avant tout commit Python**, formater puis linter en local (même version de Ruff que la CI) :

```bash
ruff format src/ tests/
ruff check --fix src/ tests/
```

> Carte des dossiers de `src/` et schéma de la base : [`docs/STRUCTURE.md`](docs/STRUCTURE.md).

---

## Repository layout

La carte complète des dossiers (`src/`, services, schéma de la base) vit dans [`docs/STRUCTURE.md`](docs/STRUCTURE.md) — source unique pour ne pas diverger.

En deux mots : le serveur central est dans `src/` (FastAPI + bot Telegram + agent Claude + dashboard + serveur WebSocket), le proxy par client dans `proxy/`, les migrations dans `alembic/versions/`, et les sources CSS du dashboard dans `dashboard-ui/`.

---

## Outils annexes

Le pilotage de Qonto en ligne de commande (ancien CLI Node.js) ne vit plus dans ce repo. Il a été déplacé dans le projet séparé `Devis-Qonto`, utilisé par le skill Claude Code `qonto-devis-et-facture`. Ce repo n'expose désormais que le bot Telegram et le serveur central (Python).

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
