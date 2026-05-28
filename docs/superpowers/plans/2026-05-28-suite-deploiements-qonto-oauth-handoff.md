# Handoff — Suite des déploiements Qonto OAuth (Phase 6 → 8)

> Document de reprise pour une nouvelle session. À jour au 2026-05-28, après la migration de
> Yarma, l'envoi du lien à Jessica, et la **validation d'un devis de bout en bout**.
> Historique : `docs/superpowers/plans/2026-05-26-qonto-oauth-migration.md` (plan complet).

## Contexte

On migre les clients de l'ancien relais (proxy Railway) vers une connexion **OAuth Qonto
directe**. Le socle OAuth est livré et déployé. Il reste à finir de migrer le **dernier client
(Jessica)**, puis (plus tard, gaté) éteindre Railway.

## État réel vérifié en prod (2026-05-28)

- **Prod = `origin/main` = commit `a5c5ae7`**. `scripts/` est dans l'image (plus besoin de monter
  le dossier à la volée). Services up (app, caddy, db, redis). Base en migration `019`.
- **Statut migration Phase 6** (`scripts/phase6_migration_status.py`) :

  | Client  | Abonnement | OAuth        | Proxy            | Lien envoyé ?              |
  |---------|------------|--------------|------------------|----------------------------|
  | Yannick | active     | **migré** ✅ | déconnecté       | oui (vague 1)              |
  | Yarma   | active     | **migré** ✅ | connecté         | oui (vague 1) — a cliqué   |
  | Jessica | active     | à migrer     | connecté         | oui (2026-05-28) — **doit cliquer** |

  → **2 migré / 3. Verrou Phase 8 : FERMÉ** (1 actif sans OAuth : Jessica).
- **Bug Caddy corrigé** (commit `457224e`) : Caddy ne routait pas `/oauth/*` vers l'app → les
  liens tombaient sur la landing page. Ajout de `handle /oauth/* { reverse_proxy app:8000 }`,
  déployé + Caddy recréé. Vérifié : tk invalide → 400 « Lien expiré », tk valide → 302 vers Qonto.
- **Devis : VALIDÉ DE BOUT EN BOUT (2026-05-28).** Un devis de test a été créé via le bot par un
  client migré et est bien arrivé dans Qonto — la fonctionnalité marche. Le scope OAuth accordé
  contient `client_invoice.write`, la permission que Qonto exige pour créer un devis
  (`POST /v2/quotes`). Il n'existe **pas** de scope « devis » séparé chez Qonto ; le message
  « devis impossible » de l'écran de consentement était un libellé trompeur. **Doute levé,
  aucun changement de scope nécessaire.**
- `qonto_subject` est vide sur le token de Yannick → confirme que la **Task 4.2 (login pur)**
  reste correctement différée (« risk #1 » : le jeton ne porte pas d'identifiant de compte stable).

## ⚠️ Modèle de déploiement (lire avant tout push)

Le push sur `main` **auto-déploie** le serveur central. Détail du `.github/workflows/deploy.yml` :

- Push sur `main` → le workflow **attend que le job CI « Lint » soit vert** (le job *Test* n'est
  PAS bloquant : il a des échecs pré-existants). Puis SSH sur le VPS :
  `git pull && docker compose build app && docker compose up -d app`.
- **L'auto-deploy ne touche que `app`.** Donc :
  - **Caddyfile** → PAS auto-déployé. Après modif : `docker compose up -d --force-recreate caddy`
    (le `--force-recreate` est obligatoire — le montage garde l'ancien fichier sinon).
  - **Nouvelles migrations Alembic** → PAS auto-jouées : `docker compose run --rm app alembic upgrade head`.
- **Avant tout commit Python** : `ruff format src/ tests/` puis `ruff check --fix src/ tests/`.
  Un fichier non formaté = job **Lint** rouge = **auto-deploy bloqué** (la prod reste en retard).
- **Après chaque push** : vérifier que la prod a suivi — `gh run list --limit 3` puis
  `ssh root@187.77.219.70 "cd /opt/agent-qonto && git rev-parse HEAD"` comparé à `origin/main`.
- Pousser sur `main` **redéploie aussi le proxy Railway** (bref redémarrage). Et le garde-fou de
  l'agent **bloque le push sur `main` sans accord explicite** — il faut le confirmer.

## Reste à faire — la suite des déploiements

### 1. Finir la Phase 6 (migrer Jessica — dernier client)

- **Jessica** : le lien lui a été envoyé le **2026-05-28** (valable 7 jours, à usage unique, non
  consommé). → Il suffit qu'elle **clique** le bouton « Connecter mon compte Qonto » dans Telegram
  et autorise. Si besoin d'un lien neuf :
  `docker compose run --rm app python -m scripts.phase6_send_connect_links --send --names 'Jessica'`
  (commandes préfixées de `ssh root@187.77.219.70 "cd /opt/agent-qonto && …"`).
- **Suivre** jusqu'à « Verrou Phase 8 : OUVERT » :
  `docker compose run --rm app python -m scripts.phase6_migration_status`

### 2. ✅ Valider un devis de bout en bout — FAIT (2026-05-28)

Un devis de test a été créé via le bot par un client migré et est bien arrivé dans Qonto. Le doute
« devis » est levé pour de bon. **Plus rien à faire ici.**

### 3. Phase 8 — éteindre Railway (GATÉ, destructif, hors Phase 6)

Ne lancer **que** quand : verrou OUVERT (0 actif sans OAuth) **et** plus aucun trafic proxy
**et** sauvegarde DB faite. Destructif → demander un feu vert explicite dédié. Ne pas anticiper.

### 4. Task 4.2 — login « Se connecter avec Qonto » pur (DIFFÉRÉ)

Dépend d'un `qonto_subject` stable, qui est revenu **vide** ici → rester différé. Si on l'attaque :
ce sera une **nouvelle route publique** → penser à ajouter le `handle` correspondant dans le
Caddyfile (voir gotcha ci-dessous), sinon elle tombera sur la landing page.

## Garde-fous & pièges (vécus pendant la migration)

- **Caddy = liste blanche de chemins.** Toute **nouvelle route publique** ajoutée à FastAPI doit
  AUSSI recevoir un bloc `handle /xxx/* { reverse_proxy app:8000 }` dans le `Caddyfile`, sinon elle
  renvoie la **landing page** (et un test « HTTP 200 » est alors un **faux positif**). C'est ce qui a
  cassé `/oauth/*`. Routes actuellement routées : `/telegram/* /stripe/* /ws/* /health /billing/*
  /dashboard/* /oauth/*`.
- **Ne pas committer le `.env`** : identifiants Qonto uniquement sur le VPS.
- **Aucun message client sans accord explicite** ; dry-run d'abord, vague par vague.

## Outils en place

- `scripts/phase6_migration_status.py` — vue de suivi (lecture seule).
- `scripts/phase6_send_connect_links.py` — envoi des liens. Dry-run par défaut ; `--send` pour
  envoyer ; `--names "A,B"` pour cibler. Sélection = abonnement actif + sans OAuth + joignable Telegram.
- `create_connect_link(db, tenant_id)` — `src/qonto/routes.py:74` (lien `?tk=` à usage unique, 7 j).
- `send_connect_qonto_message(...)` — `src/telegram/onboarding.py:52`.

## Vérification de fin de Phase 6

`docker compose run --rm app python -m scripts.phase6_migration_status` doit afficher
`Tenants actifs encore sans OAuth : 0` et `Verrou Phase 8 : OUVERT`.

## Message de reprise (à coller dans une nouvelle session)

> Reprends la suite des déploiements Qonto OAuth. Prod = `main` = `a5c5ae7`. Yannick et Yarma sont
> migrés, et un devis a été validé de bout en bout. Il ne reste que **Jessica** : son lien a été
> envoyé le 2026-05-28, on attend qu'elle clique. Lis
> `docs/superpowers/plans/2026-05-28-suite-deploiements-qonto-oauth-handoff.md`. Montre-moi d'abord
> l'état réel (`scripts/phase6_migration_status.py` sur le VPS), puis propose la suite. Rappels :
> déploiement = auto sur push main si Lint vert (Caddy & migrations restent manuels), n'envoie rien
> aux clients sans mon accord, n'éteins pas Railway, ne touche pas au `.env`.
