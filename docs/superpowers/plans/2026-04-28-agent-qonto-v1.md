# Agent Qonto V1 — Implementation Plan

> **Status: All 16 tasks implemented. Issues open on GitHub — need closing after final verification.**

> **Note (2026-05-28) :** plan historique. Il mentionne `claude-agent-sdk` / « Claude Agent SDK »,
> mais l'implémentation finale utilise le **SDK Anthropic brut** (`anthropic`, `client.messages.create()`)
> avec une boucle d'outils écrite à la main dans `src/agent/loop.py`. Une migration vers l'Agent SDK a été
> évaluée puis écartée. Le corps ci-dessous est laissé tel quel pour l'historique.

**Goal:** Build a Telegram AI agent for French freelancers to manage Qonto quotes, invoices, and business memory via voice and text.

**Architecture:** FastAPI backend with Claude Agent SDK, PostgreSQL+pgvector for multi-tenant storage and RAG, Redis for queuing, Whisper API for voice transcription. Each client gets a Railway proxy that holds their Qonto API key. Communication via WebSocket. Stripe for billing.

**Tech Stack:** Python 3.14, FastAPI, SQLAlchemy 2.0 + Alembic, asyncpg, pgvector, Redis, python-telegram-bot, claude-agent-sdk, openai (Whisper), stripe, Docker Compose

---

## Task Status

| # | Task | Issue | Commit | Status |
|---|------|-------|--------|--------|
| 1 | Project scaffold + Docker Compose | #24 | `db6c500` | Done |
| 2 | Landing page one-pager | #25 | `23548d9` | Done |
| 3 | Telegram bot webhook + /start | #26 | `757a203` | Done |
| 4 | Auth Telegram + multi-tenant DB schema | #27 | `943dfb7` | Done |
| 5 | Agent SDK Claude — stateless agent loop | #28 | `7262e9d` | Done |
| 6 | Transcription vocale (Whisper API) | #29 | `b837052` | Done |
| 7 | RAG — Memoire business (pgvector) | #30 | `da929e3` | Done |
| 8 | Memo vocal → RAG pipeline | #31 | `86c8e89` | Done |
| 9 | Proxy Railway Qonto (client-side) | #32 | `5d2e193` | Done |
| 10 | WebSocket cloud ↔ proxy | #33 | `cb61072` | Done |
| 11 | CRUD Clients & Articles via agent | #34 | `8e41a83` | Done |
| 12 | Devis (quotes) via agent | #35 | `ef721ed` | Done |
| 13 | Factures (invoices) via agent | #36 | `37ee1fb` | Done |
| 14 | Transactions & paiements | #37 | `d434355` | Done |
| 15 | Stripe billing + onboarding webhooks | #38 | `8e630a4` | Done |
| 16 | Monitoring & resilience | #39 | `a305ef9` | Done |

---

## Remaining Actions

### Close GitHub issues

All 16 issues (#24-#39) are still OPEN on GitHub. Verify acceptance criteria and close:

- [ ] Close #24 — Project scaffold
- [ ] Close #25 — Landing page
- [ ] Close #26 — Telegram bot webhook
- [ ] Close #27 — Auth + DB schema
- [ ] Close #28 — Agent SDK Claude
- [ ] Close #29 — Whisper API
- [ ] Close #30 — RAG memoire
- [ ] Close #31 — Memo vocal → RAG
- [ ] Close #32 — Proxy Railway
- [ ] Close #33 — WebSocket
- [ ] Close #34 — CRUD Clients & Articles
- [ ] Close #35 — Devis
- [ ] Close #36 — Factures
- [ ] Close #37 — Transactions & paiements
- [ ] Close #38 — Stripe billing
- [ ] Close #39 — Monitoring & resilience

### Post-V1 (issue #40 — Onboarding guide Telegram)

Implemented separately. See `docs/superpowers/plans/2026-04-28-onboarding-telegram.md` for remaining items:

- [ ] Wire `send_onboarding_messages` into Stripe webhook
- [ ] Add test for `handle_voice` gate
- [ ] Create Alembic migration for `onboarding_step` column

### Integration / deployment

- [ ] Create Alembic migrations for all models (currently tests use in-memory SQLite)
- [ ] Verify Docker Compose setup works end-to-end
- [ ] Set up `.env` with real credentials for staging
- [ ] Deploy proxy template to Railway and get the template URL
- [ ] End-to-end test: `/start` → pay → deploy proxy → send vocal
