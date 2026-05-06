# PRD — Hybrid RAG Search

> Spec issue de la session grill-me du 30/04/2026.
> Statut : **PRD valide** — pret pour triage et implementation.

---

## Problem Statement

Le systeme RAG actuel utilise une recherche purement semantique (cosine distance sur des embeddings OpenAI text-embedding-3-small stockes dans pgvector). Cette approche a trois faiblesses concretes :

1. **Valeurs exactes invisibles** — les montants (2500EUR), dates (15 mars), et noms de clients (KSA, MARIO) sont mal discrimines par les embeddings. "2500" et "3500" ont des distances cosinus quasi-identiques.
2. **Argot business ignore** — "4000 balles" n'est pas reconnu comme un montant. "balance 3 devis" n'est pas interprete comme une action de creation.
3. **Aucune metadata structuree** — les entites business detectees par `entity_detector.py` sont utilisees comme gate binaire (indexer ou pas) puis jetees. Impossible de filtrer par client, montant ou date.

Le freelance qui demande "quel memo j'ai laisse a propos de la facture KSA de mars ?" obtient des resultats bruites par des memos semantiquement proches mais factuellement hors sujet.

## Solution

Upgrader le RAG de semantic-only vers **hybrid search (semantic + full-text search PostgreSQL + metadata filtering)** avec fusion des resultats par **Reciprocal Rank Fusion (RRF)** en SQL pur. Enrichir le schema `memory_embeddings` avec des colonnes metadata structurees extraites par regex + LLM fallback.

## User Stories

1. As a freelance, I want to search my memos by client name, so that I find all notes related to a specific client (e.g. "memos MARIO")
2. As a freelance, I want exact-match search on amounts, so that querying "facture 2500" returns the right memo, not one about 3500
3. As a freelance, I want date-aware search, so that "devis de mars" returns memos from March, not semantically similar memos from other months
4. As a freelance, I want my voice memos in colloquial French to be properly indexed, so that "4000 balles" is recognized as an amount
5. As a freelance, I want Qonto data (transactions, invoices, quotes) indexed in my RAG when I consult them, so that I can cross-reference memos with financial data
6. As a freelance, I want hybrid search to handle mixed queries (semantic + keyword), so that "quel memo sur le budget KSA" leverages both meaning and exact terms
7. As a freelance, I want the search to return relevant results even when I use slang, so that "vasy balance les devis" still finds the right context
8. As a freelance, I want metadata extracted automatically from my voice memos, so that I don't have to tag or categorize anything manually
9. As a freelance, I want the agent to use RAG results intelligently, so that irrelevant results are ignored rather than confusing the response
10. As a freelance, I want my existing memos to continue working after the upgrade, so that no data is lost during migration
11. As a developer, I want structured logs for every RAG search, so that I can debug relevance issues and tune the system
12. As a developer, I want integration tests against a real pgvector instance, so that the hybrid SQL query is tested end-to-end, not just mocked

## Implementation Decisions

### Schema — table unique enrichie

La table `memory_embeddings` reste unique (pas de table par source). Nouvelles colonnes ajoutees en migration Alembic additive (non-destructive, zero downtime) :

| Colonne | Type | Description |
|---------|------|-------------|
| `source_type` | `String`, default `'memo'` | Enum logique : `memo`, `transaction`, `invoice`, `quote` (extensible `email`, `event` en V2 Gmail) |
| `client_name` | `Text`, nullable | Nom du client extrait |
| `amount` | `Numeric`, nullable | Montant extrait |
| `currency` | `Text`, default `'EUR'` | Devise |
| `reference_date` | `Date`, nullable | Date metier extraite |
| `external_id` | `Text`, nullable | ID source (transaction Qonto, numero devis) pour deduplication |
| `ts_content` | `tsvector`, generated | Colonne generated `to_tsvector('french', content)` avec index GIN |

Les donnees existantes recoivent `source_type = 'memo'` par defaut. Le `ts_content` est auto-backfille par PostgreSQL (generated column). Les metadata restent null pour l'existant.

### Retrieval — hybrid RRF en SQL pur

Une seule requete SQL avec deux CTEs :

- **CTE `semantic`** : `ORDER BY embedding <=> query_vec` (cosine distance pgvector), top 20
- **CTE `keyword`** : `WHERE ts_content @@ plainto_tsquery('french', query)`, `ORDER BY ts_rank(ts_content, q) DESC`, top 20
- **Fusion RRF** : `1/(60 + rang_semantic) + 1/(60 + rang_keyword)`, ORDER BY score RRF DESC, LIMIT 5

Le metadata filtering (`client_name`, `amount`, `reference_date`) s'ajoute comme des `WHERE` optionnels dans les deux CTEs.

L'interface publique `search_memory(session, tenant_id, query, limit)` reste inchangee. Toujours top-5, pas de score minimum — le LLM agent juge la pertinence.

Configuration FTS : `'french'`. Pas de dictionnaire de synonymes argotiques — le semantic search couvre les variantes de langage via le hybrid.

### Extraction metadata — regex + LLM fallback

1. Les regex existants dans `entity_detector.py` sont enrichis pour **extraire** les valeurs (pas juste detecter). `AMOUNT_PATTERN` retourne `(montant, devise)` au lieu de `True`.
2. Si `should_index() = True` mais aucune metadata extraite par regex, un appel LLM Haiku extrait les entites structurees en JSON.
3. Cet appel LLM est **fusionne avec l'appel resume existant** dans `process_voice_memo` — un seul prompt demande le resume ET les entites. Zero cout supplementaire.

### Chunking — adaptatif par source

- `memo` / `conversation` : pas de chunking (naturellement courts, 10-200 mots)
- `transaction` / `invoice` / `quote` : pas de chunking (un fait structure = un chunk)
- Guard `if len(tokens) > MAX_CHUNK_SIZE` dans l'indexeur comme filet de securite
- Chunking reel ajoute uniquement pour `source_type = email` en phase Gmail/Calendar

### Indexation des donnees Qonto — a la volee

Le RAG est un **complement memoriel, pas un cache exhaustif**. Les donnees Qonto sont indexees quand l'agent appelle un tool Qonto (list_transactions, get_quote, etc.). Le `external_id` empeche la duplication. L'agent accede toujours aux donnees Qonto en temps reel via ses tools — le RAG enrichit le contexte, il ne le remplace pas.

### Indexation des conversations — non

Les conversations ne sont pas indexees dans le RAG. Le contexte court terme (10 derniers messages) couvre la memoire conversationnelle. Le RAG est reserve aux sources intentionnelles (memos vocaux + donnees Qonto). L'utilisateur peut explicitement sauvegarder via le tool `save_memo`.

### Deduplication — pas pour l'instant

Pas de deduplication par similarite ni de MMR. Les volumes PME ne le justifient pas. A reevaluer si le probleme apparait en production.

### Observabilite — logs structures

Chaque appel a `search_memory` produit un log structure contenant :

- Query originale
- Nombre de hits semantic / keyword
- Top-5 resultats avec score RRF, rang semantic, rang keyword, source_type
- Metadata filters appliques
- Latence en ms

Via Python `logging` ou `structlog`. Pas de table de logs en DB — premature a ce stade.

### Modules impactes

| Module | Action | Responsabilite |
|--------|--------|---------------|
| `models/memory.py` | Modifier | Ajouter colonnes metadata au modele SQLAlchemy |
| `rag/entity_detector.py` | Modifier | Passer de gate binaire a extraction structuree (regex) |
| `rag/metadata_extractor.py` | Creer | Fusion resume + extraction LLM Haiku en un seul appel |
| `rag/search.py` | Modifier | Remplacer cosine-only par hybrid RRF (CTE SQL raw) |
| `rag/indexer.py` | Modifier | Accepter metadata, guard chunking, log structureel |
| `telegram/handlers.py` | Modifier | Brancher extraction metadata dans le pipeline memo |
| Migration Alembic | Creer | Colonnes + index GIN ts_content |
| `tests/conftest.py` | Modifier | Ajouter fixture `pg_session` testcontainers |
| Tests integration | Creer | Tests hybrid search contre pgvector reel |

## Testing Decisions

Un bon test verifie le **comportement observable** (resultats de recherche, metadata extraites), pas les details d'implementation (SQL genere, nombre d'appels internes).

### Tests unitaires (SQLite, rapides, existants)

- **`entity_detector.py`** : couverture exhaustive des cas edge — argot ("balles", "balance"), formats de montants (500EUR, 500 euros, 500EUR), dates (15/03, mars, lundi), noms de clients. Tests existants a enrichir.
- **`metadata_extractor.py`** : mock de l'appel Haiku, verification du parsing JSON de la reponse.
- Pattern existant : `tests/test_rag.py` et `tests/test_memo_pipeline.py` (mocks AsyncMock + patch).

### Tests d'integration (pgvector via testcontainers, marker `@pytest.mark.integration`)

- **`search.py` (hybrid RRF)** : seeder des memos avec metadata variees, executer des queries et verifier l'ordre des resultats. Cas cles :
  - Query exacte par nom client retourne le bon memo en premier
  - Query semantique sans keyword match fonctionne toujours
  - Query avec metadata filter (montant, date) restreint correctement
  - Query sans resultats retourne une liste vide
- **`indexer.py`** : verifier que l'embedding + metadata + ts_content sont correctement persistes.
- **Deduplication `external_id`** : verifier qu'un 2e index de la meme transaction ne cree pas de doublon.

### Infrastructure de test

- Nouvelle fixture `pg_session` dans `conftest.py` utilisant `testcontainers[postgres]` avec image pgvector.
- La fixture `db_session` SQLite existante reste pour les tests unitaires.
- CI : `pytest -m integration` execute les tests pgvector (necessite Docker).
- Dev local : `pytest` (sans marker) execute uniquement les tests unitaires rapides.

## Out of Scope

- **Gmail / Calendar** — couvert par la spec V2 separee (`2026-04-30-v2-gmail-calendar-spec.md`). Le schema est concu pour etre extensible (ajout de `source_type = email/event`) mais l'indexation email n'est pas implementee ici.
- **Chunking reel** — le guard est pose mais le decoupage ne s'active pas sur les sources actuelles. A implementer avec les emails longs (phase d).
- **Deduplication / MMR** — a reevaluer si les volumes augmentent.
- **Dictionnaire de synonymes FTS** — pas de mapping argot/formel. Le semantic couvre.
- **Reranking** — pas de modele de reranking apres le RRF. Le LLM agent suffit.
- **Table de logs search** — pas de persistence DB des recherches. Logs Python uniquement.
- **Normalisation des noms de clients** — `client_name` en texte libre, pas de FK vers une table clients.

## Further Notes

### Relation avec la spec V2 Gmail/Calendar

Cette PRD est un prerequis technique pour la V2. La ligne 112 de la spec V2 mentionne "Le RAG existant (enrichi avec les emails, meme pipeline)". Le schema et le hybrid search definis ici sont le "meme pipeline" en question. Quand la V2 sera implementee :

- `source_type` recevra les valeurs `email` et `event`
- Le chunking s'activera pour les emails longs
- Le sync periodique (polling horaire des emails) s'ajoutera a cote de l'indexation a la volee

### Formule RRF

`score = 1/(k + rang_semantic) + 1/(k + rang_keyword)` avec k=60. Les resultats absents d'un des deux rankings recoivent un score de 0 pour ce ranking. Cela retrogade naturellement les faux positifs semantiques qui n'ont aucun match keyword.
