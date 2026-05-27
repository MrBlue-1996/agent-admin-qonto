# Handoff — Migration Qonto OAuth (suite)

> Document de reprise. Le plan d'origine reste la référence :
> [`2026-05-26-qonto-oauth-migration.md`](./2026-05-26-qonto-oauth-migration.md).
> Ce handoff dit **où on en est**, **comment reprendre**, **les décisions prises
> en cours de route**, et **ce qu'il reste à faire** (avec assez de détail pour
> qu'une nouvelle session reparte sans relire tout l'historique).

Date : 2026-05-27. Branche : `claude/qonto-oauth-migration` (worktree
`.claude/worktrees/qonto-oauth-migration`). Base : `994bec9` (= `main` au départ).
**Rien n'est déployé. Aucun client impacté. 623 tests passent (0 échec).**

> **Phase 5 (identité web-first) FAITE (2026-05-27)** — inscription web, paiement
> rattaché au tenant, liaison Telegram par deep-link. 5 commits (`16578b4`→`503ee48`).
> Il ne reste que de l'**opérationnel** (Phase 6 : migrer les clients existants), un
> **point de contrôle** déjà vérifié (Phase 7) et l'**extinction Railway gatée**
> (Phase 8) ; Task 4.2 (login pur Qonto) reste différée. Voir §8 pour relancer.

---

## 1. État en un coup d'œil

| Phase | État | Note |
|---|---|---|
| 0 — Chiffrement Fernet | ✅ fait | dormant |
| 1 — Client Qonto direct (Bearer) | ✅ fait | dormant |
| 2 — Tokens : modèles, migration 018, refresh sûr | ✅ fait | **zone à risque traitée + prouvée** |
| 3 — Passerelle dual-path + swap des outils | ✅ fait | clients proxy inchangés (régression verte) |
| Connexion réelle au bac à sable | ✅ validée | l'app s'authentifie (`invalid_grant` sur faux code) |
| 4.1 — Routes OAuth start/callback (tenant connu) | ✅ fait | |
| 4.2 — Login *pur* « Se connecter avec Qonto » | ⏸️ **différé** | dépend de la validation risk #1 (e2e déployé) |
| 5 — Identité web-first (signup + Stripe + Telegram) | ✅ fait | signup web, Stripe→`tenant_id`, deep-link Telegram, migration 019 |
| 6 — Migrer les clients existants | ⬜ opérationnel | avec le propriétaire |
| 7 — Point de contrôle transactions/solde | ✅ vérifié | grep : seul `/organization` = health proxy + CLI JS (hors scope) |
| 8 — Éteindre Railway | ⬜ gaté | GATÉ sur « tous migrés » + backup DB |

---

## 2. Reprendre l'environnement

- **Python** : utiliser le venv partagé du repo principal :
  `/Users/YarmaVideos/Developer/agent-qonto/.venv/bin/python`
  (le worktree n'a pas de venv ; `pythonpath=["."]` de pytest fait pointer les
  imports sur le code du worktree). `cryptography` y est installé (dep ajoutée).
- **Tests qui touchent la base** : exporter un vrai Postgres, sinon ils *erreur*
  (la table `memory_embeddings` a une colonne `to_tsvector` que SQLite ne sait pas créer) :
  ```
  DATABASE_URL="postgresql+asyncpg://agent_qonto:agent_qonto@localhost:5432/agent_qonto" \
    /Users/YarmaVideos/Developer/agent-qonto/.venv/bin/python -m pytest -q
  ```
  Attendu : **1 échec pré-existant** `test_build_railway_messages_returns_instructions`
  (uniquement parce que `RAILWAY_TEMPLATE_URL` est vide en local — pas un bug, et
  Railway est supprimé en Phase 8).
- **Lint** : `… -m ruff check <fichiers>` (règles E,F,I,N,UP ; ligne 120).
- **`.env`** : présent dans le worktree (gitignored), contient la **config bac à
  sable** Qonto (client_id/secret/staging + URLs sandbox + clé de chiffrement
  locale). **Ne jamais committer.** La clé de chiffrement locale est jetable ;
  en prod il en faut une **différente**.
- **Vérifier une migration** (roundtrip sur base jetable, ne touche pas la base de dev) :
  ```
  psql … -c "CREATE DATABASE agent_qonto_mig;"
  DATABASE_URL=…/agent_qonto_mig alembic upgrade head     # base -> 018
  DATABASE_URL=…/agent_qonto_mig alembic downgrade -1      # 018 -> 017 (doit être propre)
  DATABASE_URL=…/agent_qonto_mig alembic upgrade head      # re-applique
  psql … -c "DROP DATABASE agent_qonto_mig;"
  ```

---

## 3. Décisions prises en cours d'exécution (à connaître avant de continuer)

1. **Identité web-first = un `User` existe toujours.** `User.telegram_user_id` est
   devenu **nullable** (migration 018). Un client inscrit par le site aura un `User`
   avec `telegram_user_id = NULL` ; Telegram le renseignera plus tard. Conséquence :
   `DashboardSession.user_id` **reste non-nullable** (pas besoin de le changer), et
   `create_session` a toujours un `user_id`. *À respecter en Phase 5 : le signup
   crée Tenant **et** User.*
2. **`api_fetch` lève `HTTPException(status, detail)`** (porté tel quel du proxy).
   La passerelle (`gateway.py`) attrape `Exception` et renvoie
   `WSResponse(status=500, error=str(e))` — **identique** à `proxy.execute_command`.
   `str(HTTPException(404, …))` vaut `"404: …"`, ce que `_is_qonto_not_found`
   (dans `src/dashboard/sync.py`) sait reconnaître → comportement facturation inchangé.
3. **Aiguillage dual-path** (`src/qonto/gateway.py`) : token OAuth présent → appel
   direct ; sinon **import paresseux** de `ws_manager` + repli proxy. Le swap dans les
   7 fichiers outils est un **alias d'import** (`qonto_gateway as ws_manager`) → les
   tests existants (qui patchent `module.ws_manager`) restent verts sans modif.
   `src/websocket/health.py` garde le **vrai** `ws_manager` (il ne ping que le proxy).
4. **Migration 018 vérifiée** par roundtrip up/down sur base jetable (voir §2).
5. **`REQUIRED_PRODUCTION_FIELDS`** inclut désormais `qonto_encryption_key`,
   `qonto_oauth_client_id`, `qonto_oauth_client_secret`, `qonto_oauth_redirect_uri`.
   → **en prod, le serveur refuse de démarrer si elles manquent** (voir §6 Déploiement).
6. **Phase 4 découpée** : le **parcours « connecter » d'un tenant connu** est fait
   (lien `?tk=` ou session dashboard). Le **login pur par Qonto** est différé car il
   dépend de risk #1 (voir §5).
7. **`QontoOAuthState.tenant_id` est resté NON-nullable** (le `/start` actuel fournit
   toujours un tenant). Pour le login pur (Task 4.2), il faudra le rendre **nullable**
   (state de login sans tenant, résolu par `qonto_subject` au retour).

---

## 4. Validation risk #1 (le verrou du login pur) — comment faire

**Question ouverte** : le jeton OAuth Qonto porte-t-il un identifiant de compte
**stable** (claim `sub`) qui nous permette de reconnaître un client qui revient ?
Tant que ce n'est pas confirmé, Task 4.2 reste différée.

- `src/qonto/routes.py::_extract_subject` essaie déjà de lire `sub` depuis `id_token`
  puis l'`access_token` (décodage JWT sans vérif de signature, usage purement local).
- **Pour valider, il faut un VRAI jeton** → donc compléter le parcours navigateur
  (autoriser → callback). Le callback doit être **joignable à l'URL de redirection
  enregistrée** (`https://bot.yannick.tech/oauth/qonto/callback`). Deux options :
  - **Tunnel (recommandé, n'impacte pas la prod)** : lancer le serveur en local,
    exposer via ngrok, **ajouter l'URL du tunnel comme redirect URI** dans l'app
    Qonto **bac à sable**, faire le parcours, inspecter le jeton reçu.
  - **Déployer la branche sur le VPS** (impacte le bot de prod — voir §6).
- **Si `sub` est présent et stable** → implémenter Task 4.2 (login par subject).
  **Sinon** → repli login assisté par email (déjà en place sur `/dashboard/login`).

---

## 5. Reste à faire

> **En bref (au 2026-05-27)** — Phases 0→5 ✅, Phase 7 ✅. **Il reste :**
> 1. **Phase 6** — migrer les clients existants vers OAuth (opérationnel, **avec le
>    propriétaire**) : leur envoyer le lien « Se connecter avec Qonto » (`create_connect_link`).
> 2. **Déploiement VPS** quand tu le décides (voir §6 : variables `.env` + migrations 018 **et 019**).
> 3. **Phase 8** — éteindre Railway (**gatée** : 100 % migrés + backup DB ; destructif).
> 4. **Task 4.2** (login *pur* « Se connecter avec Qonto ») — reste **différée** (dépend de risk #1, §4).
>
> Le détail est ci-dessous ; les blocs marqués ✅ sont gardés comme **journal de ce qui est fait**.

### Task 4.2 — Login unifié « Se connecter avec Qonto » (différé, voir §4)
- Rendre `QontoOAuthState.tenant_id` **nullable** (modèle `src/models/qonto_oauth.py`
  + migration 018, re-vérifier roundtrip).
- `/oauth/qonto/start` sans `tk` ni session → créer un **state de login** (tenant
  NULL) et rediriger vers l'autorisation.
- `/oauth/qonto/callback` : si `state.tenant_id` est NULL → résoudre le tenant par
  `qonto_subject` (table `qonto_oauth_tokens`, colonne `qonto_subject` déjà indexée).
  Si introuvable → repli email.
- `src/dashboard/routes.py:437` (`login.html`) : ajouter le bouton « Se connecter
  avec Qonto » → `/oauth/qonto/start`. Garder le formulaire email en secours.

### Phase 5 — Identité web-first ✅ FAIT (2026-05-27)
- **5.1 Inscription web** : `POST /signup` (`src/web/signup.py`, monté dans `main.py`) →
  crée **Tenant + User(telegram NULL)** → lien de connexion Qonto → Checkout Stripe avec
  `success_url` qui enchaîne **droit sur `/oauth/qonto/start?tk=…`** (choix produit
  **« Direct vers Qonto »** : après paiement, le navigateur file sur l'autorisation
  Qonto). Formulaire « S'inscrire » ajouté sur `landing/index.html`. Tests
  `tests/test_web_signup.py`.
- **5.2 Stripe rattaché au tenant** : `create_checkout_session(tenant_id, …, success_url)`
  porte `tenant_id` en metadata ; le webhook retrouve le compte par `tenant_id`, passe
  `paid` (**sans rétrograder un compte déjà `active`** — l'ordre Stripe ↔ navigateur n'est
  pas garanti), **ne crée plus de ProxyConnection**, et pousse « Se connecter avec Qonto »
  sur Telegram **si** un chat est déjà lié (sinon le navigateur prend le relais).
- **5.3 Telegram secondaire (deep-link)** : `/start <code>` (via `context.args`) relie le
  chat au compte web (`src/telegram/linking.py` ; table `telegram_link_codes` ;
  **migration 019** ; roundtrip up/down/up vérifié). `/start` sans code et inconnu →
  « inscris-toi sur le site ». `get_or_create_tenant` **remplacé par
  `get_tenant_for_telegram`** (ne crée plus rien ; tous les handlers tolèrent None).
  Le dashboard expose `GET /dashboard/connect-telegram` → `t.me/<bot>?start=<code>`.
- **Onboarding Railway retiré** (devenu mort) : `build_railway_messages`,
  `send_onboarding_messages`, `schedule_setup_reminder` + leurs tests. `activate_tenant_on_proxy_connect`
  **gardé** (encore appelé par `src/websocket/server.py` pour les clients proxy en dual-path).
  La config `railway_template_url` reste (proxy encore déployé) → retrait en Phase 8.
- *Helper* : `src/qonto/routes.py::create_connect_link(db, tenant_id)` génère un `tk`
  (lien « connecter », usage unique, 7 j) — réutilisé par le signup et réutilisable en Phase 6.

### Phase 6 — Migrer les clients existants (opérationnel, avec le propriétaire)
- Vue admin/SQL : tenants avec `qonto_oauth_tokens` vs avec `ProxyConnection`.
- Envoyer le lien `create_connect_link` à chaque client actif. Proxy reste déployé
  pendant la fenêtre. **GATE Phase 8** : 0 tenant actif sans token OAuth.

### Phase 7 — Point de contrôle ✅ VÉRIFIÉ (2026-05-27)
- `grep` fait : les seuls `/organization` restants sont le **health proxy**
  (`proxy/src/routes/health.py`, clients dual-path) et le **CLI JS** de l'opérateur
  (`src/qonto.js`, hors scope). Le parcours **OAuth / web ne lit jamais** `/transactions`
  ni `/organization`. Aucune suppression. `qonto_pending_payments`, `/solde`, `/recap`,
  `src/dashboard/recap.py` conservés (basés factures/devis).

### Phase 8 — Éteindre Railway (DERNIER, GATÉ)
- Gate dur : 0 tenant sans token + aucun trafic proxy depuis 1-2 semaines + **backup DB**.
- Déplacer `WSCommand/WSResponse` → `src/qonto/protocol.py` (maj imports) ; supprimer
  le repli de la passerelle (sans token → `WSResponse(401, "Qonto non connecté")`) ;
  supprimer `proxy/`, `src/websocket/`, `ProxyConnection`, fonctions proxy de
  `resilience.py`, `railway_template_url`, magic-link si remplacé ; **migration 019**
  `drop_table("proxy_connections")` ; réécrire `tests/test_websocket.py`,
  `tests/test_monitoring.py`.

---

## 6. Déploiement (⚠️ important)

- Le push sur `main` **ne déploie pas** le VPS (déploiement **manuel** :
  `ssh root@187.77.219.70 …`). Le proxy Railway s'auto-déploie au push tant qu'il existe.
- **Avant de déployer cette branche sur le VPS**, renseigner dans le `.env` du VPS :
  `QONTO_ENCRYPTION_KEY` (en **générer une nouvelle**, ≠ celle locale),
  `QONTO_OAUTH_CLIENT_ID`, `QONTO_OAUTH_CLIENT_SECRET`, `QONTO_OAUTH_REDIRECT_URI`,
  et les **URLs de PROD**. Modèle prêt à l'emploi : **`.env.production.example`**
  (section « Qonto OAuth / API »). **Sinon le serveur refuse de démarrer**
  (`REQUIRED_PRODUCTION_FIELDS`).
- App OAuth de **prod** : ✅ **validée** chez Qonto (2026-05-27). Identifiants de prod
  à poser **directement sur le VPS**, jamais dans le chat.
- Après déploiement : appliquer les **migrations 018 puis 019** (`alembic upgrade head`) sur la base de prod.
  (019 = table `telegram_link_codes`, ajoutée en Phase 5 ; roundtrip up/down déjà vérifié en local.)

---

## 7. Fichiers livrés sur la branche

**Commits** (de `994bec9` exclu jusqu'à HEAD, **18 au total**).
*Phases 0→4 + docs* : `c9ba1ab` Fernet · `21cd39d` config Qonto · `af8d70b` client Bearer ·
`fdd152d` modèles + migration 018 · `1a7bbb4` OAuth échange/refresh · `a9908d1` cycle de vie tokens ·
`0b32358` passerelle dual-path · `b09d2b5` swap des outils · `bb8c488` routes OAuth start/callback ·
`be2e26f` + `88d8390` + `2fdd6c3` handoff/env.
*Phase 5* : `16578b4` code de liaison Telegram (+ migration 019) · `e8b5292` Telegram secondaire
(`/start <code>`, get-only) · `24f1b9f` dashboard « Connecter Telegram » · `6fa5e9e` Stripe → `tenant_id`
(plus de proxy) · `503ee48` inscription web `POST /signup` · `f3259a7` handoff (Phase 5 livrée).

**Nouveaux (Phases 0→4)** : `src/security/encryption.py`, `src/qonto/{__init__,config,api_client,oauth,tokens,gateway,routes}.py`,
`src/models/qonto_oauth.py`, `alembic/versions/20260526_018_*.py`,
`tests/test_{encryption,qonto_api_client,qonto_oauth,qonto_tokens,qonto_gateway,oauth_routes}.py`.

**Nouveaux (Phase 5)** : `src/web/{__init__,signup}.py`, `src/telegram/linking.py`,
`src/models/telegram_link.py`, `alembic/versions/20260527_019_add_telegram_link_codes.py`,
`tests/test_{web_signup,telegram_link}.py`.

**Modifiés** : `pyproject.toml` (+cryptography), `src/config.py`, `src/models/{__init__,tenant}.py`,
`src/main.py` (routers OAuth + web), `src/dashboard/{sync,routes}.py` + `templates/dashboard.html`,
6 outils `src/agent/tools/*` (swap d'import), `src/telegram/{handlers,auth,onboarding}.py`,
`src/billing/{stripe_checkout,webhooks}.py`, `landing/index.html`, `.env.production.example`.
Tests existants mis à jour : `tests/test_{stripe,onboarding,telegram_handlers,telegram_auth}.py`.

---

## 8. Relancer dans une nouvelle session Claude

Tout le travail est sur la branche git **`claude/qonto-oauth-migration`** (18 commits ;
**locale, pas encore poussée**). Rien n'est perdu : supprimer le worktree ne supprime
**pas** la branche (les commits restent dans le dépôt git).

**Pour reprendre :**
1. Ouvrir une nouvelle session Claude Code dans ce projet.
2. Se placer sur la branche : worktree existant `.claude/worktrees/qonto-oauth-migration`,
   ou `git checkout claude/qonto-oauth-migration`. ⚠️ Le handoff n'est visible **que sur
   cette branche** — il faut s'y placer avant de le lire.
3. Coller ce message de départ :

   > Reprends la migration Qonto OAuth. Le travail est sur la branche
   > `claude/qonto-oauth-migration` — place-t'y d'abord (checkout ou worktree). Lis
   > `docs/superpowers/plans/2026-05-26-qonto-oauth-migration-handoff.md` (état + reprise).
   > **Les Phases 0→5 et 7 sont faites** (toute la partie code ; 623 tests passent).
   > Aide-moi pour la **Phase 6** : migrer les clients existants vers OAuth en leur
   > envoyant le lien « Se connecter avec Qonto » (`create_connect_link`). C'est
   > opérationnel — propose d'abord la vue de suivi (tenants avec/ sans token OAuth).
   > **Ne déploie rien, n'éteins pas Railway (Phase 8) et ne touche pas aux clients en
   > prod sans mon accord explicite.**

   *(Si on veut déployer d'abord : voir §6 — variables `.env` du VPS + `alembic upgrade
   head` qui applique 018 puis 019. Déploiement VPS manuel, jamais automatique.)*

**`.env` :** le `.env` sandbox (gitignored) **ne suit pas la branche**. Les tests n'en ont
**pas besoin** (données simulées). Il ne sert qu'aux **tests de connexion réels** et au
**lancement local du serveur** (utile pour tester le parcours signup → Qonto de bout en
bout en bac à sable). Le recréer depuis les valeurs sandbox, en s'appuyant sur
`.env.production.example` comme modèle de clés. En prod : variables posées **directement
sur le VPS** (voir §6), jamais dans le chat.

**Base de tests :** les tests qui touchent la base ont besoin d'un Postgres local
(préfixe `DATABASE_URL=…`, voir §2), sinon ils *erreur* (pas un bug du code).
