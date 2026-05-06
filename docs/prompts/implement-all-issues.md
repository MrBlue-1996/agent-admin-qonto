# Prompt : Implémenter les 19 issues ouvertes en parallèle

Copie-colle ce prompt dans une nouvelle session Claude Code.

---

Tu es un dev sénior. Tu dois implémenter les 19 issues GitHub ouvertes du repo `agent-qonto` en lançant des subagents en parallèle via git worktrees. Chaque subagent implémente une issue, commit, push, et crée une PR vers `main`.

## Architecture du projet

- **Backend central** : FastAPI + SQLAlchemy async + PostgreSQL (pgvector) + Redis
- **Proxy Railway** : FastAPI léger dans `proxy/`, un par client, communique via WebSocket
- **Bot Telegram** : webhook dans `src/telegram/`
- **Agent Claude** : boucle agentic dans `src/agent/loop.py`, tools dans `src/agent/tools/`
- **RAG** : embeddings OpenAI + pgvector dans `src/rag/`
- **Billing** : Stripe dans `src/billing/`
- **Tests** : pytest + pytest-asyncio dans `tests/`
- **Migrations** : Alembic dans `alembic/versions/`
- **Python 3.12+**, deps dans `pyproject.toml`

## Fichiers clés

```
src/agent/loop.py          — agent loop, TOOLS[], _TOOL_DISPATCH{}, _WRITE_TOOLS set, run_agent()
src/agent/context.py       — build_context() charge les 20 derniers messages + RAG
src/agent/tools/            — qonto_clients.py, qonto_invoices.py, qonto_quotes.py, qonto_reports.py, memory.py, transcribe.py
src/models/                — tenant.py (Tenant, User), memory.py (MemoryEmbedding), conversation.py, proxy.py, subscription.py
src/rag/                   — embeddings.py, indexer.py, search.py, entity_detector.py
src/telegram/              — handlers.py, bot.py, auth.py, onboarding.py
src/billing/               — stripe_checkout.py, webhooks.py, usage.py
src/websocket/             — server.py (WSManager), protocol.py, health.py
src/monitoring/            — resilience.py
proxy/src/                 — main.py, ws_client.py, qonto_client.py, routes/
alembic/versions/          — 20260429_001_initial_schema.py (seule migration existante)
tests/                     — 20 fichiers test_*.py
```

## Conventions

- Async partout (AsyncSession, async def)
- Tools agent : déclarer dans TOOLS[] + ajouter à _TOOL_DISPATCH + si write: _WRITE_TOOLS
- Tests : mocks avec unittest.mock.AsyncMock, pas de DB réelle
- Migrations : Alembic, fichier nommé `YYYYMMDD_NNN_description.py`
- Pas de comments sauf si le WHY est non-évident
- Commit message en anglais, format : `feat: description (#issue_number)`

## Plan d'exécution — 3 waves

### WAVE 1 — Sans dépendances (lancer tous en parallèle via worktrees)

**Agent 1 — Issue #60 : `qonto_client_update` tool**
- Fichiers : `src/agent/tools/qonto_clients.py`, `src/agent/loop.py`, `tests/test_qonto_tools.py`
- Ajouter `qonto_client_update(tenant_id, client_id, update_data)` qui envoie PATCH via WS
- Déclarer le tool dans TOOLS[], _TOOL_DISPATCH, _WRITE_TOOLS
- Tests unitaires (PATCH envoyé, error propagation)
- PR: `feat: add qonto_client_update tool (#60)`

**Agent 2 — Issue #33 : WS proxy auto-start**
- Fichier : `proxy/src/main.py`
- Ajouter un lifespan context manager FastAPI qui lance `ws_connect()` de `proxy/src/ws_client.py` en background task
- Tests : vérifier que le lifespan appelle ws_connect
- PR: `feat: auto-start WebSocket client on proxy startup (#33)`

**Agent 3 — Issue #13 : Annulation facture**
- Fichiers : `proxy/src/routes/invoices.py`, `src/agent/tools/qonto_invoices.py`, `src/agent/loop.py`, `tests/test_qonto_invoices.py`
- Ajouter endpoint proxy `POST /invoices/{id}/cancel`
- Ajouter tool `qonto_cancel_invoice(tenant_id, invoice_id)` avec confirmation obligatoire
- PR: `feat: add invoice cancellation (#13)`

**Agent 4 — Issue #15 : Marquer facture payée**
- Fichiers : `proxy/src/routes/invoices.py`, `src/agent/tools/qonto_invoices.py`, `src/agent/loop.py`, `tests/test_qonto_invoices.py`
- Ajouter endpoint proxy `POST /invoices/{id}/mark_paid`
- Ajouter tool `qonto_mark_invoice_paid(tenant_id, invoice_id)`
- PR: `feat: add mark invoice as paid (#15)`

**Agent 5 — Issue #22 : Export données ZIP**
- Fichiers : `src/agent/tools/export.py` (nouveau), `src/agent/loop.py`, `src/telegram/handlers.py`, `tests/test_export.py` (nouveau)
- Tool `export_data(tenant_id)` qui query memory_embeddings + conversation_messages + génère ZIP en mémoire
- ZIP contient `memos.json`, `conversations.json`
- Envoyer le ZIP comme document Telegram via `context.bot.send_document()`
- PR: `feat: data export as ZIP via Telegram (#22)`

**Agent 6 — Issue #45 : Recherche entreprise française**
- Fichiers : `src/agent/tools/company_search.py` (nouveau), `src/agent/loop.py`, `tests/test_company_search.py` (nouveau)
- Tool `search_company(query)` qui appelle `https://recherche-entreprises.api.gouv.fr/search?q={query}&per_page=5`
- Retourne nom, SIRET, adresse, TVA intra pour chaque résultat
- Pas de clé API nécessaire (API publique gratuite)
- PR: `feat: French company search via public API (#45)`

**Agent 7 — Issue #51 : Fix boucle devis**
- Fichiers : `src/agent/loop.py` (system prompt), `src/agent/loop.py` (post-tool ref extraction)
- Ajouter règles 5-6 au system prompt : "résoudre IDs via list avant d'agir", "confirmation = action sur existant"
- Après chaque write tool call, extraire `[ref:tool_name id=X, number=Y]` et l'appendre au message assistant persisté
- Tests : vérifier que les refs sont extraites et persistées
- PR: `fix: quote loop — prompt rules + persistent refs (#51)`

**Agent 8 — Issue #46 : Schema migration metadata + tsvector**
- Fichiers : `alembic/versions/20260503_002_add_metadata_columns.py` (nouveau), `src/models/memory.py`
- Migration additive : ajouter `source_type`, `client_name`, `amount`, `currency`, `reference_date`, `external_id` à memory_embeddings
- Ajouter colonne generated `ts_content` tsvector + index GIN
- Mettre à jour le modèle SQLAlchemy MemoryEmbedding
- PR: `feat: schema migration — metadata columns + tsvector (#46)`

**Agent 9 — Issue #53 : Table tenant_profile**
- Fichiers : `alembic/versions/20260503_003_add_tenant_profile.py` (nouveau), `src/models/tenant_profile.py` (nouveau), `src/agent/context.py`, `tests/test_agent_loop.py`
- Migration : table `tenant_profile(id UUID PK, tenant_id FK UNIQUE, profile_json JSONB, profile_prompted BOOLEAN DEFAULT FALSE, created_at, updated_at)`
- Modèle SQLAlchemy TenantProfile
- Modifier `build_context()` pour injecter le profil tenant (si existant) comme message system avant la conversation
- PR: `feat: tenant_profile table + context injection (#53)`

**Agent 10 — Issue #56 : Table client_context**
- Fichiers : `alembic/versions/20260503_004_add_client_context.py` (nouveau), `src/models/client_context.py` (nouveau), `src/agent/tools/qonto_clients.py`, `tests/test_qonto_tools.py`
- Migration : table `client_context(id UUID PK, tenant_id FK, client_id TEXT, client_name TEXT, context_json JSONB, created_at, updated_at)` + index unique (tenant_id, client_id)
- Modèle SQLAlchemy ClientContext
- Modifier `qonto_client_find()` : si pas de fiche → fetch quotes+invoices pour ce client → créer la fiche → enrichir le résultat retourné
- PR: `feat: client_context table + bootstrap on first client_find (#56)`

### WAVE 2 — Dépend de Wave 1 (lancer après merge/completion de la wave 1)

**Agent 11 — Issue #47 : Entity detector extraction structurée** (dépend de #46)
- Fichier : `src/rag/entity_detector.py`, `tests/test_memo_pipeline.py`
- Garder `should_index()` comme gate booléen
- Ajouter `extract_entities(text) -> dict` qui retourne `{client_name, amount, currency, reference_date}` (nullable)
- Regex enrichis : argot ("4000 balles"), formats variés (500EUR, 2.5k€), dates FR (15/03, "mars", "lundi prochain")
- PR: `feat: structured entity extraction from text (#47)`

**Agent 12 — Issue #54 : Onboarding business description** (dépend de #53)
- Fichiers : `src/telegram/onboarding.py`, `src/agent/loop.py`, `tests/test_onboarding.py`
- Après passage en `active` + `profile_prompted = False` : l'agent propose "Tu veux me donner quelques infos sur ton activité ?"
- Si l'user répond : Haiku extrait → remplit `profile_json` → `profile_prompted = True`
- Si l'user dit "plus tard" : `profile_prompted = True`, fiche vide
- PR: `feat: onboarding business description flow (#54)`

**Agent 13 — Issue #55 : Enrichissement tenant_profile via Haiku** (dépend de #53)
- Fichiers : `src/agent/loop.py`, `src/agent/tenant_enrichment.py` (nouveau), `tests/test_tenant_enrichment.py` (nouveau)
- Task background fire-and-forget après chaque turn dans `run_agent()`
- Haiku reçoit dernier échange + profil actuel → extrait faits business → met à jour `profile_json`
- Si rien de nouveau → pas d'écriture DB
- PR: `feat: post-conversation tenant_profile enrichment via Haiku (#55)`

**Agent 14 — Issue #57 : Enrichissement client_context post-tool-call** (dépend de #56)
- Fichiers : `src/agent/loop.py`, `src/agent/client_enrichment.py` (nouveau), `tests/test_client_enrichment.py` (nouveau)
- Task background après chaque write tool call lié à un client
- Parsing déterministe du tool result → maj fiche `client_context`
- Pas de LLM, pas de doublon
- PR: `feat: deterministic client_context enrichment post-tool-call (#57)`

**Agent 15 — Issue #58 : Enrichissement client_context post-conversation via Haiku** (dépend de #56)
- Fichiers : `src/agent/client_enrichment.py`, `tests/test_client_enrichment.py`
- Task background fire-and-forget après chaque turn
- Haiku identifie quel client est mentionné + extrait faits → maj `client_context`
- PR: `feat: post-conversation client_context enrichment via Haiku (#58)`

**Agent 16 — Issue #59 : Script bootstrap clients existants** (dépend de #56)
- Fichier : `scripts/bootstrap_client_contexts.py` (nouveau)
- CLI : `python -m scripts.bootstrap_client_contexts`
- Pour chaque tenant actif → liste clients Qonto via WS → fetch quotes+invoices → crée fiche `client_context`
- Idempotent, log de progression, gestion erreurs (proxy down = skip tenant)
- PR: `feat: one-shot bootstrap script for existing client contexts (#59)`

### WAVE 3 — Dépend de Wave 2 (lancer après merge/completion de la wave 2)

**Agent 17 — Issue #48 : Hybrid search RRF** (dépend de #46 + #47)
- Fichier : `src/rag/search.py`, `tests/test_rag.py`
- Remplacer `search_memory()` par une requête SQL avec 2 CTEs : `semantic` (cosine pgvector) + `keyword` (ts_content @@ plainto_tsquery)
- Fusion RRF : `1/(60 + rank_semantic) + 1/(60 + rank_keyword)`
- Metadata filtering optionnel (client_name, amount, reference_date) dans les WHERE des CTEs
- Interface publique inchangée : `search_memory(session, tenant_id, query, limit=5)`
- Log structuré JSON des résultats (scores semantic, keyword, RRF)
- PR: `feat: hybrid RRF search in SQL (#48)`

**Agent 18 — Issue #49 : Metadata extractor LLM** (dépend de #47)
- Fichier : `src/rag/metadata_extractor.py` (nouveau), `tests/test_metadata_extractor.py` (nouveau)
- Un seul appel Haiku retourne résumé + metadata JSON `{client_name, amount, currency, reference_date}`
- Appelé en fallback quand les regex (#47) n'ont rien extrait mais `should_index() = True`
- Coût LLM identique à aujourd'hui (fusionne l'appel résumé existant de `process_voice_memo`)
- PR: `feat: LLM metadata extractor — fused summary + extraction (#49)`

**Agent 19 — Issue #50 : Indexer upgrade + wiring complet** (dépend de #46 + #47 + #49)
- Fichiers : `src/rag/indexer.py`, `src/telegram/handlers.py`, `tests/test_memo_pipeline.py`
- `index_text()` accepte metadata optionnelles et les persiste dans les nouvelles colonnes
- Guard chunking : MAX_CHUNK_SIZE = 2000 chars
- Pipeline complet dans handlers.py : transcription → should_index() → extract_entities() → si vide: metadata_extractor LLM → index_text(metadata) → résumé user
- PR: `feat: indexer upgrade + full memo pipeline wiring (#50)`

## Instructions pour chaque subagent

Chaque subagent doit :
1. Créer un worktree (`isolation: "worktree"`)
2. Créer une branche depuis `main` nommée `feat/issue-{number}-{slug}`
3. Lire les fichiers existants avant d'éditer
4. Implémenter selon la spec ci-dessus
5. Écrire les tests unitaires
6. Lancer `python -m pytest tests/ -x -q` pour vérifier que tout passe
7. Commit : `feat: description (#number)`
8. Push + créer la PR vers `main` avec `gh pr create`

## Lancement

Lance les **10 agents de Wave 1** en parallèle immédiatement. Une fois tous terminés, lance les **6 agents de Wave 2**. Puis les **3 agents de Wave 3**.

Pour chaque wave, utilise `Agent(isolation: "worktree")` pour que chaque subagent travaille sur sa propre copie du repo sans conflit.

Après chaque wave, vérifie que les PRs sont créées et les tests passent. Ferme chaque issue GitHub avec `gh issue close {number} --reason completed` une fois la PR créée.
