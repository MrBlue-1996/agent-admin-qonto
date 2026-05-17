# PRD — Auth v2 : Clerk + architecture sécurité-first

> **Statut** : document de réflexion, pas d'implémentation pour l'instant.
> **Livrables** :
> 1. Ce fichier sera déplacé dans `docs/superpowers/specs/2026-05-16-auth-v2-clerk.md`
> 2. Un export PDF du PRD sera généré dans `docs/superpowers/specs/2026-05-16-auth-v2-clerk.pdf`, schémas inclus, via le skill `anthropic-skills:pdf`

---

## Context

Aujourd'hui, agent-qonto identifie chaque tenant par son `telegram_user_id` (seule contrainte unique sur la table `users` — voir [src/models/tenant.py:21-30](src/models/tenant.py)). Quand un nouveau client tape `/start`, [src/telegram/auth.py:7-37](src/telegram/auth.py) crée un `Tenant` + un `User` à la volée. L'email Stripe sert ensuite à se reconnecter au dashboard via un magic link envoyé par mail ([src/dashboard/email_login.py:42-114](src/dashboard/email_login.py)), mais l'email n'est jamais stocké côté nous — on requête l'API Stripe à chaque login.

Ce couplage fort entre identité ↔ Telegram ↔ Stripe pose plusieurs problèmes :

- Telegram est l'unique point d'entrée et l'unique clé d'identité
- Stripe est devenu une preuve d'identité par défaut, plus seulement un moyen de paiement
- Pas de signup web → friction à l'acquisition

**Cible v2** : un compte (email + mot de passe) géré par **Clerk** comme provider d'identité externe est l'identité canonique. Telegram devient un canal lié au compte. Stripe redevient un simple moyen de paiement.

**Principe directeur** (aligné sur la mémoire "creds Qonto jamais chez nous") : **on ne stocke aucun secret utilisateur**. Pas de mot de passe (Clerk), pas de credentials Qonto (proxy chez le client), pas de numéro de carte (Stripe). On stocke uniquement les pointeurs (`clerk_user_id`, `stripe_customer_id`, `qonto_proxy_token_hash`). Notre surface d'attaque sur les credentials est **zéro**.

**Aucun backlog ni PRD existant** sur ce sujet (vérifié dans `BACKLOG.md`, `docs/superpowers/specs/`, `docs/superpowers/plans/`).

---

## Décisions cadres (validées avec l'utilisateur)

| Décision | Choix v2 |
|---|---|
| Provider d'identité | **Clerk** (hosted pages + webhooks Svix-signés) |
| Point d'entrée | Site web → Clerk Sign-Up → Stripe → Telegram (optionnel) |
| Cardinalité compte ↔ Qonto | 1 compte Clerk = 1 tenant en v2 (multi-tenant reporté en v3) |
| Telegram | Optionnel — le compte vit pleinement via le dashboard web sans Telegram |
| Migration legacy | Wizard à la prochaine ouverture dashboard, OTP email obligatoire avant binding Clerk |

---

## A. Justification des choix architecturaux (le "pourquoi")

### A.1 Pourquoi Clerk plutôt que rouler notre propre auth

| Critère | Clerk | DIY (passlib + magic links maison) |
|---|---|---|
| Surface de code custom | ~150 LOC (middleware + webhook) | ~800 LOC (hashing, salt, reset, vérif, MFA, anti-bruteforce) |
| Stockage des mots de passe | **0 (chez Clerk)** | Hash bcrypt/scrypt en DB chez nous |
| Conformité SOC2/RGPD | Hérité de Clerk (SOC2 Type II, ISO 27001) | À documenter et auditer nous-mêmes |
| Reset password | Géré (email + token rotation) | À développer, tester, monitorer |
| Vérification email | Géré (template + lien signé) | À développer, héberger un service mail fiable |
| Anti-bruteforce | Géré (rate limit + lockout) | À développer + tests de charge |
| MFA / SSO (futur) | Toggle dans le dashboard Clerk | Refonte de tout le module auth |
| Rotation des secrets de signature | Automatique (JWKS) | Manuel, risque humain |
| Coût | Gratuit < 10k MAU, puis $25 + $0.02/MAU | "Gratuit" mais ~10 jours-homme de dev + maintien |

**Conclusion** : pour 50 paying users en v1 visés, Clerk coûte 0€ et nous évite ~10 jours de dev + un risque permanent sur le hash des mots de passe. Le **gain de sécurité est réel** : nous n'avons jamais de mot de passe en clair, ni en mémoire, ni en logs, ni dans une base que nous backupons.

### A.2 Pourquoi 1 compte = 1 tenant en v2

Le multi-tenancy (un compte qui gère plusieurs Qonto) introduit :
- Un modèle de membership (`user ↔ tenant` n-n via `tenant_members` avec rôles)
- Une UI de switching de contexte (header dropdown)
- Une gestion des invitations
- Des règles d'autorisation par rôle (admin / membre / lecteur)

Ce n'est **pas la priorité business** (les 25 beta testeurs sont des entrepreneurs solos), et c'est ~2-3 jours-homme. Mettre en v3 quand le besoin émergera, en s'appuyant sur Clerk Organizations (déjà supporté nativement).

### A.3 Pourquoi Telegram optionnel

- Permet le canal web pur (dashboard) sans dépendance à Telegram
- Ouvre la porte à WhatsApp, Slack, email-only sans refacto
- Réduit la friction signup (un canal de plus à configurer = -X% de conversion)

### A.4 Pourquoi on garde l'email chez nous malgré Clerk

`users.email` sert exclusivement à :
1. Matching legacy lors du binding (`WHERE email = clerk_user.email`)
2. Affichage dans le dashboard (sans appel API Clerk à chaque page)
3. Émission de notifications produit (récap mensuel) sans dépendre de Clerk Email

C'est un **cache local**, pas une source de vérité. Si Clerk update l'email, on le synchronise via webhook `user.updated`. Pas de risque de désynchro.

### A.5 Pourquoi OTP email obligatoire pour le binding legacy

Le cookie magic-link Telegram suffit à prouver "je contrôle ce Telegram". Mais avant de **lier un compte Clerk** au tenant, on veut une **deuxième preuve indépendante** : la possession de l'email Stripe. Le binding écrit `clerk_user_id` sur un tenant qui peut contenir des données financières — il mérite une vérification renforcée.

Coût : 1 email + 1 input OTP. Bénéfice : un attaquant qui aurait piqué un magic link Telegram (peu probable, mais possible si le canal Telegram est compromis) ne peut pas binder un compte Clerk arbitraire.

---

## B. Modèle de sécurité

### B.1 Modèle de menaces

| Acteur | Capacité | Objectif | Mitigation principale |
|---|---|---|---|
| Internet (non-auth) | Accès aux URLs publiques | Découverte de comptes, énumération, DoS | Rate limit, anti-énumération, no leak |
| Attaquant avec un cookie de session volé | Acceder en tant que user | Lire/exfiltrer données du tenant | JWT court (60s) + rotation Clerk, HSTS, cookie Secure + HttpOnly + SameSite |
| Attaquant avec accès au canal Telegram du user | Émettre `/dashboard` puis suivre le lien | Prendre le contrôle du compte | Binding Clerk gated par OTP email (2e canal) |
| Attaquant en MITM réseau (wifi ouvert) | Sniff trafic clair | Voler tokens, mots de passe | TLS partout, HSTS preload, no HTTP fallback |
| Attaquant qui forge un webhook | Faire arriver un faux user.created | Créer/binder un user arbitraire | Vérif signature Svix stricte (timestamp ±5min, secret 32 bytes) |
| Insider chez nous (devops malveillant) | Accès DB + serveur | Lire mots de passe | **Aucun mot de passe en DB** — défense par design |
| Insider chez Clerk | Accès aux mots de passe Clerk | Login en tant qu'utilisateur | Hors scope — risque vendor accepté ; mitigé par audit Clerk (SOC2 Type II) |
| Bot scrapeur sur signup | Créer comptes en masse | Spam, abus du quota | Clerk a captcha intégré (Turnstile/hCaptcha), rate limit Clerk côté signup |

### B.2 Contrôles déployés

#### B.2.1 Vérification JWT Clerk (tout middleware d'auth)

```
1. Récupère le JWT depuis cookie __session OU header Authorization
2. Refuse si alg != RS256 (jamais HS256, jamais none)
3. Récupère la clé publique via JWKS cache (TTL 1h, refresh proactif)
4. Vérifie signature
5. Vérifie iss == settings.clerk_issuer (ex: https://clean-elf-42.clerk.accounts.dev)
6. Vérifie azp ∈ settings.clerk_authorized_parties (notre frontend domain)
7. Vérifie aud == settings.clerk_audience (notre backend identifier)
8. Vérifie exp > now, nbf < now (tolerance 10s)
9. Si l'une de ces vérifs échoue → 401, log audit (no leak du motif)
```

#### B.2.2 Vérification webhook Clerk (Svix)

```
1. Endpoint POST /api/webhooks/clerk
2. Lit headers svix-id, svix-timestamp, svix-signature
3. Refuse si svix-timestamp est hors ±5 min (anti-replay temporal)
4. Recompute HMAC-SHA256(secret, svix_id + "." + svix_timestamp + "." + body)
5. Compare en temps constant (hmac.compare_digest) avec svix-signature
6. INSERT INTO webhook_events_seen (svix_id) — UNIQUE constraint
   → si conflit, return 200 immédiatement (idempotence stricte)
7. Parse body en pydantic strict (refus tout champ inconnu)
8. Dispatch sur event_type
```

#### B.2.3 Cookies & headers

| Header / Cookie | Valeur | Raison |
|---|---|---|
| `__session` (Clerk) | `Secure; HttpOnly; SameSite=Lax; Domain=.gary.tld` | Bloque accès JS, bloque CSRF cross-site, propagation sous-domaines |
| `Strict-Transport-Security` | `max-age=63072000; includeSubDomains; preload` | Force TLS, listé sur HSTS preload |
| `Content-Security-Policy` | `default-src 'self'; script-src 'self' 'unsafe-inline' clerk.app; frame-src clerk.app` | Bloque XSS, n'autorise que Clerk |
| `X-Frame-Options` | `DENY` | Anti-clickjacking |
| `X-Content-Type-Options` | `nosniff` | Anti-MIME sniffing |
| `Referrer-Policy` | `strict-origin-when-cross-origin` | Pas de leak d'URLs sensibles |

#### B.2.4 Rate limiting (slowapi)

| Endpoint | Limite | Raison |
|---|---|---|
| `POST /api/webhooks/clerk` | 100/min/IP | Pic Clerk attendu en cas de retry massif, on absorbe largement |
| `POST /dashboard/telegram/link/request` | 10/min/user | Évite l'inondation de codes |
| `POST /dashboard/setup-credentials/otp` | 5/min/IP + 5/jour/email | Anti-bruteforce sur l'OTP |
| `GET /dashboard/setup-credentials/verify-otp` | 5/tentative/email puis lockout 1h | Anti-bruteforce sur le code à 6 chiffres |
| Tout autre endpoint dashboard | 60/min/user (auth) | Anti-abus généraliste |

#### B.2.5 Secrets

| Secret | Stockage | Rotation |
|---|---|---|
| `CLERK_SECRET_KEY` | `.env` VPS, jamais commit | Manuel, tous les 90 jours, via Clerk dashboard |
| `CLERK_WEBHOOK_SECRET` | `.env` VPS, jamais commit | Manuel, tous les 90 jours |
| `STRIPE_*` | Inchangé | Inchangé |
| OTP codes (email binding) | Jamais stockés en clair, SHA-256 → `legacy_binding_otps.code_hash` | TTL 10 min, max 5 tentatives, single-use |
| Telegram link codes | SHA-256 → `telegram_link_codes.code_hash` | TTL 15 min, single-use |

Pas de secret en hard-code, pas de secret en log. CI vérifie via `gitleaks` (à ajouter).

#### B.2.6 Validation des inputs

- Tous les payloads JSON (webhook, form POST) parsés via Pydantic strict (`model_config = ConfigDict(extra='forbid')`)
- Limite de taille de body : 1 MB max (FastAPI `request.body` size guard)
- Email : validation RFC 5321 + normalisation lowercase + `idna.encode` pour l'IDN

### B.3 Audit logs

Nouvelle table `audit_events` (immutable, append-only) :

```
audit_events (
    id              UUID PK,
    occurred_at     DateTime(tz) NOT NULL DEFAULT now(),
    event_type      String(50) NOT NULL,   -- 'user.created', 'binding.completed', 'login', 'logout', 'webhook.received', 'otp.failed', ...
    actor_user_id   UUID nullable FK users(id),
    target_tenant_id UUID nullable FK tenants(id),
    ip_address      Inet nullable,
    user_agent      String(500) nullable,
    metadata        JSONB           -- détails event-specific, jamais de PII ni de secret
)
INDEX (occurred_at), INDEX (actor_user_id), INDEX (event_type, occurred_at)
```

Événements loggés (liste non exhaustive) :
- `auth.login.success` / `auth.login.failure`
- `auth.logout`
- `webhook.clerk.received` (svix_id, event_type)
- `webhook.clerk.rejected` (motif redacted, IP)
- `binding.otp.sent` / `binding.otp.failed` / `binding.completed`
- `tenant.created` / `tenant.deleted`
- `telegram.linked` / `telegram.unlinked`
- `dashboard.access.denied`

**Rétention** : 13 mois (rolling). Cron de purge dans `src/dashboard/cron.py`.

### B.4 RGPD / suppression

1. Clerk webhook `user.deleted` → soft-delete `User` (ajout `users.deleted_at`).
2. Cron quotidien : hard-delete des PII (`first_name`, `email` → NULL) des users `deleted_at < now() - 30 days`.
3. **Conservation comptable** : on garde `stripe_customer_id`, `stripe_subscription_id`, et les `Action`/`Quote`/`Invoice` historiques (legal hold 10 ans pour la France). Ces records sont anonymisés (FK vers user supprimé devient NULL, on garde un `audit_events` qui dit "user X anonymized at ...").
4. Endpoint `GET /dashboard/account/export` (phase 5) : export ZIP de toutes les données du user. Pas dans le scope v2.

### B.5 Réponse aux incidents

| Scénario | Procédure |
|---|---|
| `CLERK_SECRET_KEY` leak suspecté | Rotation immédiate via Clerk dashboard, redéploiement VPS, audit des sessions actives via Clerk API, broadcast Telegram aux users si > 24h non détecté |
| Session JWT compromise individuelle | Révocation via Clerk API (`sessions.revoke(session_id)`), force re-login |
| Faille découverte dans Clerk | Suivre leur security advisory, patch SDK Python, communiquer aux users si exposition |
| Brèche DB (data leak côté nous) | Pas de mots de passe à révoquer (chez Clerk). Annonce RGPD < 72h via [CNIL](https://www.cnil.fr/fr/notifier-une-violation-de-donnees-personnelles). Audit des `audit_events` pour scope. |
| Webhook Clerk forgé exploité | `webhook_events_seen` permet de tracer ; révocation `CLERK_WEBHOOK_SECRET` ; audit des users créés depuis le dernier checkpoint |

---

## C. Modèle de données

### C.1 Modifications sur `users`

| Colonne | Type | Contrainte | Note |
|---|---|---|---|
| `clerk_user_id` | `String(50)` | UNIQUE partiel (WHERE non NULL), nullable | Format `user_2ab...`, source de vérité Clerk |
| `email` | `String(320)` | indexed, non unique côté nous | Cache local — Clerk garantit l'unicité |
| `created_at` | `DateTime(tz)` | server_default `now()` | Observabilité |
| `last_login_at` | `DateTime(tz)` | nullable | Observabilité |
| `deleted_at` | `DateTime(tz)` | nullable | Soft-delete RGPD |

**Pas ajouté** (Clerk gère) : `password_hash`, `email_verified_at`, MFA fields.

### C.2 Suppression de `users.telegram_user_id` (extraction vers `user_telegram_channels`)

```
user_telegram_channels (
    id                UUID PK,
    user_id           UUID FK users(id) ON DELETE CASCADE,
    telegram_user_id  BigInt UNIQUE NOT NULL,
    telegram_chat_id  BigInt,
    linked_at         DateTime(tz)
)
```

### C.3 Nouvelles tables

```
telegram_link_codes (
    id            UUID PK,
    user_id       UUID FK users(id) ON DELETE CASCADE,
    code_hash     String(64) UNIQUE,    -- sha256(code 8 chars base32)
    expires_at    DateTime(tz),         -- TTL 15 min
    consumed_at   DateTime(tz) nullable
)

legacy_binding_otps (
    id           UUID PK,
    user_id      UUID FK users(id) ON DELETE CASCADE,
    code_hash    String(64),           -- sha256(6 chars numériques)
    sent_to_email String(320) NOT NULL,
    attempts     Int DEFAULT 0,        -- lockout après 5
    expires_at   DateTime(tz),         -- TTL 10 min
    consumed_at  DateTime(tz) nullable
)

webhook_events_seen (
    svix_id      String(50) PK,        -- idempotence clé
    received_at  DateTime(tz) DEFAULT now()
)

audit_events (
    id              UUID PK,
    occurred_at     DateTime(tz) DEFAULT now(),
    event_type      String(50),
    actor_user_id   UUID FK users(id) nullable,
    target_tenant_id UUID FK tenants(id) nullable,
    ip_address      Inet nullable,
    user_agent      String(500) nullable,
    metadata        JSONB
)
```

### C.4 Disparitions (phase 3)

- `dashboard_sessions` : remplacée par le cookie Clerk
- `dashboard_magic_links` : conservée uniquement pour le flow `/dashboard` Telegram (création de session Clerk server-to-server)
- `email_login.py` : supprimé

### C.5 Migrations Alembic

1. **017_add_clerk_id_and_audit** — colonnes `clerk_user_id`, `email`, `created_at`, `last_login_at`, `deleted_at` sur `users` ; tables `audit_events`, `webhook_events_seen`, `legacy_binding_otps`.
2. **018_extract_telegram_channels** — tables `user_telegram_channels`, `telegram_link_codes` ; backfill depuis `users.telegram_user_id`.
3. **019_drop_legacy_columns** — drop `users.telegram_user_id`, drop `dashboard_sessions`.

---

## D. Flows

### D.1 Signup nouveau client

1. Landing → CTA `/signup` → 302 vers Clerk Sign-Up hosted.
2. User crée son compte (email + mdp + captcha Clerk + vérif email).
3. Webhook `user.created` arrive avec signature Svix → vérif → INSERT idempotent via `webhook_events_seen`.
4. Handler crée `Tenant` + `User(clerk_user_id, email, first_name)`. Log `tenant.created` dans `audit_events`.
5. Clerk redirige user vers `/dashboard/welcome` (cookie `__session` posé).
6. `welcome` vérifie via middleware Clerk, poll DB 3× pour le webhook si pas encore arrivé (fallback : crée user à partir de `clerk_client.get_user(jwt.sub)` au 4e essai).
7. Redirige vers Stripe Checkout, `metadata.user_id = user.id`.
8. Stripe webhook → `Subscription` + `ProxyConnection` créés. Log `payment.received` dans `audit_events`.

### D.2 Login

1. `/dashboard/login` → 302 vers Clerk Sign-In.
2. Auth Clerk (captcha + rate-limit Clerk natif).
3. Retour `/dashboard` avec cookie `__session`. Middleware valide JWT, charge `User`. Log `auth.login.success`.

### D.3 Password reset

100% Clerk. Aucun code chez nous. Audit minimal côté nous (log `auth.password_reset` quand on observe une session avec un `pwd_reset_required` claim).

### D.4 Lier Telegram depuis le dashboard

1. `POST /dashboard/telegram/link/request` (auth Clerk requise). Génère code base32 8 chars, INSERT `telegram_link_codes(code_hash=sha256(code), TTL 15min)`. Log `telegram.link.requested`.
2. Renvoie deep link `t.me/<bot>?start=link-<code>`.
3. User clique → bot reçoit `/start link-<code>` → handler consomme le code via UPDATE-WHERE en temps constant, INSERT `user_telegram_channels`. Log `telegram.linked`.
4. Refus si Telegram déjà lié à un autre user (UNIQUE constraint sur `telegram_user_id`).

### D.5 Migration legacy (renforcée par OTP)

1. Legacy user tape `/dashboard` dans Telegram → magic link envoyé (flow existant, conservé).
2. Click → cookie session legacy posé (flow existant).
3. GET `/` → middleware détecte legacy session → vérifie `user.clerk_user_id IS NULL` → redirect `/dashboard/setup-credentials`.
4. **Étape 1 — OTP email** :
   - Wizard affiche : "Pour sécuriser ton compte, on t'envoie un code à 6 chiffres sur ton email Stripe."
   - POST `/dashboard/setup-credentials/send-otp` → récupère email via API Stripe (`stripe.Customer.list`), génère code numérique 6 chars, INSERT `legacy_binding_otps`, envoie le code par email. Log `binding.otp.sent`.
   - User entre le code dans le wizard → POST `/dashboard/setup-credentials/verify-otp`. Vérifie hash en temps constant. Lockout après 5 échecs. Log `binding.otp.{success,failed,lockout}`.
5. **Étape 2 — Sign-Up Clerk** :
   - Après OTP validé, on génère un `binding_token` (signed JWT côté nous, TTL 10 min, scope=`legacy-binding`, payload `{user_id, verified_email}`).
   - On redirige vers Clerk Sign-Up avec `email` pré-rempli et **immutable** (via `unsafeMetadata.binding_token`).
   - User crée son mdp Clerk.
   - Webhook `user.created` arrive avec `unsafe_metadata.binding_token`. Handler :
     - Vérifie le JWT binding_token (signature, expiration, scope)
     - Vérifie que `data.email_address` == `binding_token.verified_email` (sinon refus)
     - UPDATE `users SET clerk_user_id, email = data.email, last_login_at = now() WHERE id = binding_token.user_id`
     - Log `binding.completed`
6. Clerk redirige vers `/dashboard` → middleware Clerk → dashboard OK.

**Pourquoi cette complexité** : un magic-link Telegram seul ne suffit pas à autoriser le binding (un attaquant qui aurait accès au Telegram du user peut binder son propre compte Clerk). L'OTP email apporte une **deuxième preuve indépendante de possession** (le canal email Stripe). Cf. §A.5.

---

## E. Endpoints

| Méthode | Path | Rôle | Auth requise |
|---|---|---|---|
| GET | `/signup` | Redirige vers Clerk Sign-Up | Non |
| GET | `/dashboard/login` | Redirige vers Clerk Sign-In | Non |
| GET | `/dashboard/logout` | Détruit session Clerk, redirect / | Cookie Clerk |
| POST | `/api/webhooks/clerk` | Reçoit événements Clerk | Signature Svix |
| GET | `/dashboard/welcome` | Post-signup → Stripe Checkout | Cookie Clerk |
| POST | `/dashboard/telegram/link/request` | Génère code | Cookie Clerk |
| GET | `/dashboard/setup-credentials` | Page wizard, étape 1 (OTP) | Cookie legacy (magic link) |
| POST | `/dashboard/setup-credentials/send-otp` | Envoie OTP par email | Cookie legacy |
| POST | `/dashboard/setup-credentials/verify-otp` | Valide OTP, génère binding_token | Cookie legacy |
| GET | `/dashboard/setup-credentials/clerk-redirect` | Redirige vers Clerk Sign-Up avec binding_token | Cookie legacy + binding_token |
| (bot) | `/start link-<code>` | Lie un Telegram | Code valide |

**Supprimés en phase 3** : `POST /dashboard/login`, `/dashboard/password-reset/*`, `/dashboard/email/verify` (tout chez Clerk).

---

## F. Fichiers à créer / modifier

### À créer

- `src/auth/clerk_client.py` — wrapper `clerk-backend-api` : `verify_jwt`, `get_user`, `create_session`.
- `src/auth/clerk_middleware.py` — middleware FastAPI : valide cookie/JWT, charge `request.state.user`, applique tous les contrôles §B.2.1.
- `src/auth/clerk_webhooks.py` — endpoint webhook : vérif Svix, idempotence, dispatch `user.created/updated/deleted`.
- `src/auth/audit.py` — helper `log_event(event_type, actor, target, ip, metadata)` async insert dans `audit_events`.
- `src/auth/security_headers.py` — middleware FastAPI qui pose tous les headers §B.2.3.
- `src/dashboard/setup_credentials.py` — wizard avec étape OTP + binding_token.
- `src/dashboard/telegram_linking.py` — `POST /dashboard/telegram/link/request`.
- `src/models/audit.py` — `AuditEvent`, `WebhookEventSeen`, `LegacyBindingOTP`.
- `src/models/user_channels.py` — `UserTelegramChannel`, `TelegramLinkCode`.
- `alembic/versions/20260516_017_add_clerk_id_and_audit.py`
- `alembic/versions/20260516_018_extract_telegram_channels.py`
- `alembic/versions/20260516_019_drop_legacy_columns.py`
- Tests : `tests/test_clerk_middleware.py`, `tests/test_clerk_webhook.py`, `tests/test_legacy_binding_otp.py`, `tests/test_security_headers.py`, `tests/test_audit_log.py`, `tests/test_telegram_linking.py`.

### À modifier

- [src/models/tenant.py](src/models/tenant.py) — colonnes Clerk, drop `telegram_user_id` (phase 3)
- [src/telegram/auth.py](src/telegram/auth.py) — lookup via `UserTelegramChannel`
- [src/telegram/handlers.py](src/telegram/handlers.py) — `handle_start` gère `link-<code>`
- [src/billing/stripe_checkout.py](src/billing/stripe_checkout.py) — metadata `user_id`
- [src/billing/webhooks.py](src/billing/webhooks.py) — lookup via `metadata.user_id`
- [src/dashboard/auth.py](src/dashboard/auth.py) — déprécié phase 3
- [src/dashboard/email_login.py](src/dashboard/email_login.py) — supprimé phase 3 (remplacé par flow OTP du wizard)
- [src/dashboard/routes.py](src/dashboard/routes.py) — wire routes + middleware
- [src/main.py](src/main.py) — register middlewares (Clerk + security headers)
- [src/config.py](src/config.py) — variables `CLERK_*`, `BINDING_TOKEN_SECRET`
- [requirements.txt](requirements.txt) — `clerk-backend-api`, `svix`, `slowapi`
- [.env.example](.env.example), [.env.production.example](.env.production.example) — variables Clerk
- [landing/index.html](landing/index.html) — CTA → `/signup`
- ~8 call sites Telegram → helper `get_telegram_chat_id(user)`

---

## G. Livraison en 3 phases

Séquence réduite à 3 phases (au lieu de 5) : on regroupe ce qui n'a pas de bénéfice à être livré séparément.

| Phase | Contenu | Durée estimée | Risque |
|---|---|---|---|
| **1 — Fondation sécurisée** | Création tenant Clerk (Dev + Prod). Migrations 017+018. Middleware Clerk + endpoint webhook installés. Audit logs opérationnels. Security headers en place. Toutes routes acceptent encore le cookie legacy en parallèle. | 3 jours | Bas — rien d'user-visible, full back-compat |
| **2 — Bascule des nouveaux + wizard legacy** | Landing pointe vers `/signup` Clerk. Webhook crée `Tenant` + `User`. Stripe metadata bascule sur `user_id`. Wizard legacy `/dashboard/setup-credentials` avec OTP. Toutes les routes dashboard passent par middleware Clerk. Lien Telegram via code. | 4 jours | Moyen — touche le flow critique des paying users |
| **3 — Cleanup** | Migration 019 (drop `telegram_user_id`, drop `dashboard_sessions`). Suppression `email_login.py`, sessions custom. | 1 jour | Bas — purement nettoyage |

**Total** : ~8 jours-homme. Hors phase 5 polish (multi-tenant, OAuth social, fusion de comptes admin) qui sera planifiée séparément quand le besoin émergera.

---

## H. Plan de vérification

### Tests pytest

- `tests/test_clerk_middleware.py` — JWT valide → user chargé ; alg=none rejeté ; signature invalide → 401 ; exp passé → 401 ; iss mauvais → 401 ; azp non autorisé → 401 ; user absent en DB → redirect `/setup-credentials`.
- `tests/test_clerk_webhook.py` — signature Svix valide acceptée ; timestamp hors fenêtre rejeté ; signature invalide rejetée ; svix-id replay rejeté (idempotence) ; `user.created` → Tenant + User créés ; `user.deleted` → soft-delete ; `user.updated` → email synchronisé.
- `tests/test_legacy_binding_otp.py` — OTP envoyé à l'email Stripe ; mauvais code échoue ; 5 mauvais codes → lockout 1h ; OTP expiré rejeté ; OTP single-use ; binding_token signe correctement le user_id verified_email ; binding rejette si email Clerk ≠ verified_email.
- `tests/test_security_headers.py` — HSTS, CSP, X-Frame-Options, X-Content-Type-Options, Referrer-Policy présents sur toutes les réponses.
- `tests/test_audit_log.py` — chaque événement loggable insère une row ; pas de PII / secret dans `metadata` ; rétention purge > 13 mois.
- `tests/test_telegram_linking.py` — code 8 chars unique, idempotence consume, double-link refusé.
- `tests/test_stripe.py` — webhook checkout lit `metadata.user_id`, fallback `telegram_user_id` phase 1, idempotence webhook préservée.

### Validation manuelle E2E

1. **Signup neuf** — landing → /signup → Clerk → email + mdp + captcha → vérif email → /dashboard/welcome → Stripe → retour → dashboard OK + cookie Clerk visible (DevTools).
2. **Lien Telegram** — dashboard → bouton → code + deep link → `/start link-XXX` → bot confirme → reload dashboard → badge "Lié" → message vocal Telegram → agent répond pour le bon tenant.
3. **Migration legacy** — fixture pre-prod : user existant Telegram-only → /dashboard depuis Telegram → magic link → wizard étape 1 (OTP envoyé à email Stripe) → entrer code → étape 2 (Clerk Sign-Up email immutable) → mdp Clerk → webhook bind → dashboard OK + audit log `binding.completed`.
4. **OTP attaque** — 5 mauvais codes → 6e tentative → écran lockout 1h.
5. **Webhook forgé** — POST `/api/webhooks/clerk` avec signature factice → 401 + audit log `webhook.clerk.rejected`.
6. **Session compromise simulée** — copier cookie `__session`, l'utiliser sur un autre navigateur, révoquer la session via Clerk dashboard → accès refusé en < 60s (rotation JWT).
7. **Forgot password** — Clerk Sign-In → "Forgot password ?" → flow Clerk → re-login OK.
8. **RGPD** — user demande suppression → admin trigger `user.deleted` côté Clerk → webhook → soft-delete → cron T+30j → PII anonymisée mais subscription Stripe conservée.

### Mocks (`tests/conftest.py`)

- `mock_clerk_client` — stubs API Clerk
- `clerk_jwt(user_id, email, exp_in=300, ...)` — fabrique de JWT signés par clé RSA test
- `mock_clerk_webhook(event_type, data, svix_id=..., timestamp=now)` — payload Svix signé avec secret test
- `legacy_user_factory` — User avec telegram_user_id, sans clerk_user_id
- `clerk_user_factory` — User avec clerk_user_id, sans Telegram

---

## I. Schémas analytiques

### I.1 Architecture sécurité (qui parle à qui, quoi est signé/vérifié)

```mermaid
flowchart LR
    subgraph Internet
        Br[Navigateur]
        TG[Bot Telegram]
        Em[Inbox email user]
    end
    subgraph ClerkCloud[Clerk Cloud]
        SI[Sign-In hosted]
        SU[Sign-Up hosted]
        JM[JWT minting]
        WS[Webhook Sender Svix]
        JWKS[JWKS endpoint]
    end
    subgraph StripeCloud[Stripe]
        SC[Checkout]
        SW[Webhook signed]
    end
    subgraph Nous["Notre serveur (FastAPI sur VPS)"]
        SH[Security Headers middleware]
        CM[Clerk Middleware<br/>vérif JWT + JWKS cache]
        WH[/POST /api/webhooks/clerk<br/>vérif Svix HMAC/]
        Routes[Routes /dashboard/*]
        OTP[OTP wizard]
        Stripe[Stripe handler]
        AL[Audit Log]
    end
    subgraph DBPG[Postgres]
        Tab1[users]
        Tab2[webhook_events_seen]
        Tab3[legacy_binding_otps]
        Tab4[audit_events]
    end

    Br -->|TLS + cookie __session| SH
    SH --> CM
    CM -->|fetch public key| JWKS
    CM --> Routes
    CM --> AL
    SU --> JM
    SI --> JM
    JM -->|cookie __session| Br
    WS -->|svix-signature HMAC| WH
    WH -->|idempotence check| Tab2
    WH --> Tab1
    WH --> AL
    OTP --> Em
    OTP --> Tab3
    OTP --> AL
    Stripe --> SC
    SW -->|stripe signature| Stripe
    AL --> Tab4
    TG -->|webhook bot| Routes
    Routes -->|create session| JM

    style CM fill:#ffd23f,stroke:#0d1b2a,color:#0d1b2a
    style WH fill:#ffd23f,stroke:#0d1b2a,color:#0d1b2a
    style OTP fill:#ffd23f,stroke:#0d1b2a,color:#0d1b2a
    style SH fill:#1fb46a,stroke:#0d1b2a,color:#ffffff
    style AL fill:#7a5cff,stroke:#0d1b2a,color:#ffffff
    style JM fill:#2b6cff,stroke:#0d1b2a,color:#ffffff
    style WS fill:#2b6cff,stroke:#0d1b2a,color:#ffffff
```

**Composants en jaune** = contrôles sécurité custom chez nous. **Vert** = en-tête sécurité passifs. **Violet** = audit logs.

---

### I.2 Flow signup avec contrôles sécurité

```mermaid
sequenceDiagram
    actor U as Client
    participant Br as Navigateur
    participant CK as Clerk
    participant S as Notre Serveur
    participant DB as Postgres
    participant AL as audit_events

    U->>Br: 1. Click "Créer mon compte"
    Br->>S: 2. GET /signup
    S-->>Br: 3. 302 vers Clerk Sign-Up
    Br->>CK: 4. Affiche form + Cloudflare Turnstile
    U->>CK: 5. email + mdp (+ captcha)
    CK->>U: 6. Email de vérification (lien signé Clerk)
    U->>CK: 7. Click vérif
    CK->>S: 8. POST /api/webhooks/clerk<br/>headers: svix-id, svix-timestamp, svix-signature
    S->>S: 9. Vérif timestamp ±5min, HMAC SHA256 const-time
    S->>DB: 10. INSERT webhook_events_seen (svix_id)<br/>(UNIQUE → idempotent)
    S->>DB: 11. CREATE Tenant + User
    S->>AL: 12. LOG tenant.created
    S-->>CK: 13. 200 OK
    CK->>Br: 14. Redirect + cookie __session<br/>(Secure HttpOnly SameSite=Lax)
    Br->>S: 15. GET /dashboard/welcome<br/>cookie __session
    S->>CK: 16. Fetch JWKS (cache 1h)
    S->>S: 17. Vérif JWT: alg=RS256, iss, azp, aud, exp
    S->>DB: 18. SELECT user WHERE clerk_user_id=jwt.sub
    S->>AL: 19. LOG auth.login.success
    S-->>Br: 20. Redirect Stripe Checkout
```

---

### I.3 Flow migration legacy avec OTP (sécurité renforcée)

```mermaid
flowchart TD
    Start([Legacy user]) --> A[/dashboard depuis Telegram/]
    A --> B[Magic link envoyé]
    B --> C{Click dans 5 min?}
    C -->|Non| Z1([Expiré, retry])
    C -->|Oui| D[Cookie legacy posé]
    D --> E[GET /]
    E --> F{clerk_user_id<br/>IS NULL?}
    F -->|Non| H[Dashboard normal]
    F -->|Oui| G["Page /dashboard/setup-credentials"]

    G --> OTP1[Étape 1: OTP email]
    OTP1 --> OS[POST send-otp<br/>récupère email via Stripe API]
    OS --> EM[Envoi 6 chiffres<br/>vers email Stripe]
    EM --> UI[User saisit le code]
    UI --> VOT[POST verify-otp]
    VOT --> CR{Code correct?<br/>tentatives < 5?}
    CR -->|Non, échec| FAIL[Log binding.otp.failed<br/>increment attempts]
    FAIL --> CHK{attempts >= 5?}
    CHK -->|Oui| LK[Lockout 1h<br/>Log binding.otp.lockout]
    CHK -->|Non| UI
    CR -->|Oui| OK1[Log binding.otp.success<br/>Génère binding_token JWT]

    OK1 --> OTP2[Étape 2: Sign-Up Clerk]
    OTP2 --> CSU[Redirect Clerk Sign-Up<br/>email pré-rempli, immutable<br/>unsafe_metadata.binding_token]
    CSU --> UPW[User crée mdp Clerk]
    UPW --> WH[Webhook user.created]
    WH --> VBT{binding_token<br/>signature OK?<br/>scope=legacy-binding?<br/>expiré?}
    VBT -->|Non| REF[Refus 401<br/>Log webhook.rejected]
    VBT -->|Oui| MAT{Email Clerk ==<br/>binding_token.email?}
    MAT -->|Non| REF
    MAT -->|Oui| BIND[UPDATE users SET<br/>clerk_user_id, email]
    BIND --> AL[Log binding.completed]
    AL --> P[Redirect /dashboard<br/>cookie Clerk valide]
    P --> H

    style F fill:#ffd23f,stroke:#0d1b2a,color:#0d1b2a
    style CR fill:#ffd23f,stroke:#0d1b2a,color:#0d1b2a
    style VBT fill:#ffd23f,stroke:#0d1b2a,color:#0d1b2a
    style MAT fill:#ffd23f,stroke:#0d1b2a,color:#0d1b2a
    style G fill:#e23a72,stroke:#0d1b2a,color:#ffffff
    style H fill:#1fb46a,stroke:#0d1b2a,color:#ffffff
    style LK fill:#e23a3a,stroke:#0d1b2a,color:#ffffff
    style REF fill:#e23a3a,stroke:#0d1b2a,color:#ffffff
    style AL fill:#7a5cff,stroke:#0d1b2a,color:#ffffff
```

**Lecture** : 3 vérifications indépendantes avant binding effectif — (a) OTP correct, (b) signature `binding_token`, (c) match d'email entre token et Clerk. Failure modes loggés. Lockout sur force brute.

---

### I.4 Modèle de données cible (avec tables sécurité)

```mermaid
erDiagram
    TENANTS ||--|{ USERS : "1..n"
    TENANTS ||--o| SUBSCRIPTIONS : "0..1"
    TENANTS ||--o| PROXY_CONNECTIONS : "0..1"
    USERS ||--o{ USER_TELEGRAM_CHANNELS : "0..n"
    USERS ||--o{ TELEGRAM_LINK_CODES : "0..n"
    USERS ||--o{ LEGACY_BINDING_OTPS : "0..n"
    USERS ||--o{ AUDIT_EVENTS : "actor"
    TENANTS ||--o{ AUDIT_EVENTS : "target"

    TENANTS {
        uuid id PK
        string name
        string onboarding_step
    }
    USERS {
        uuid id PK
        string clerk_user_id "NEW, UNIQUE partial"
        string email "NEW, indexed"
        string first_name
        uuid tenant_id FK
        datetime created_at "NEW"
        datetime last_login_at "NEW"
        datetime deleted_at "NEW, soft-delete RGPD"
    }
    USER_TELEGRAM_CHANNELS {
        uuid id PK "NEW"
        uuid user_id FK
        bigint telegram_user_id "UNIQUE"
        bigint telegram_chat_id
        datetime linked_at
    }
    TELEGRAM_LINK_CODES {
        uuid id PK "NEW"
        uuid user_id FK
        string code_hash "UNIQUE"
        datetime expires_at
        datetime consumed_at
    }
    LEGACY_BINDING_OTPS {
        uuid id PK "NEW — sécurité binding"
        uuid user_id FK
        string code_hash "sha256(6 chars)"
        string sent_to_email
        int attempts "lockout >= 5"
        datetime expires_at "TTL 10 min"
        datetime consumed_at
    }
    WEBHOOK_EVENTS_SEEN {
        string svix_id PK "idempotence webhooks"
        datetime received_at
    }
    AUDIT_EVENTS {
        uuid id PK "NEW — append-only"
        datetime occurred_at
        string event_type
        uuid actor_user_id FK "nullable"
        uuid target_tenant_id FK "nullable"
        inet ip_address "nullable"
        string user_agent
        jsonb metadata "pas de PII ni secret"
    }
    SUBSCRIPTIONS {
        uuid id PK
        uuid tenant_id FK "UNIQUE"
        string stripe_customer_id
        string plan
        string status
    }
    PROXY_CONNECTIONS {
        uuid id PK
        uuid tenant_id FK "UNIQUE"
        string shared_token_hash
        bool is_connected
    }
```

---

### I.5 Couches sécurité (defense en profondeur)

```mermaid
flowchart TB
    Att([Attaquant Internet])
    Att --> L1
    subgraph L1[Couche 1 — Périmètre]
        TLS[TLS 1.3 + HSTS preload]
        CDN[Cloudflare WAF + DDoS]
        RL1[Rate limit IP global]
    end
    L1 --> L2
    subgraph L2[Couche 2 — Headers]
        CSP[Content-Security-Policy]
        XF[X-Frame-Options DENY]
        SC[Cookie Secure HttpOnly SameSite]
    end
    L2 --> L3
    subgraph L3[Couche 3 — Auth]
        CKJ[Clerk JWT verif strict<br/>alg+iss+azp+aud+exp]
        SVX[Svix HMAC webhooks]
        OTP[OTP email pour binding]
        BTK[binding_token JWT]
    end
    L3 --> L4
    subgraph L4[Couche 4 — Logique métier]
        RL2[Rate limit /endpoint/user]
        IDEMP[Idempotence svix_id]
        TIM[Compare temps constant]
        PYDV[Pydantic validation stricte]
    end
    L4 --> L5
    subgraph L5[Couche 5 — Data]
        NSECR[Aucun mot de passe stocké]
        SD[Soft-delete RGPD]
        AUD[Audit log append-only]
        ENCR[Postgres at-rest encryption]
    end
    L5 --> L6
    subgraph L6[Couche 6 — Observabilité]
        SENTRY[Sentry alerts]
        AUDQ[Requêtes audit_events]
        CLERKD[Clerk dashboard sessions actives]
    end

    style L1 fill:#fbfaf6,stroke:#0d1b2a
    style L2 fill:#f3f1ea,stroke:#0d1b2a
    style L3 fill:#ffd23f,stroke:#0d1b2a,color:#0d1b2a
    style L4 fill:#1fb46a,stroke:#0d1b2a,color:#ffffff
    style L5 fill:#2b6cff,stroke:#0d1b2a,color:#ffffff
    style L6 fill:#7a5cff,stroke:#0d1b2a,color:#ffffff
```

**Lecture** : 6 couches indépendantes. Un attaquant doit traverser TLS → headers → JWT auth → logique métier → DB → observabilité (où il sera détecté). **Aucune couche unique n'est un single point of failure de la sécurité.**

---

## Fichiers critiques (référence rapide)

- [src/models/tenant.py](src/models/tenant.py) — schéma users/tenants
- [src/telegram/auth.py](src/telegram/auth.py) — `get_or_create_tenant`
- [src/telegram/handlers.py](src/telegram/handlers.py) — `handle_start`
- [src/billing/webhooks.py](src/billing/webhooks.py) — `_handle_checkout_completed`
- [src/billing/stripe_checkout.py](src/billing/stripe_checkout.py) — metadata
- [src/dashboard/auth.py](src/dashboard/auth.py) — sessions custom (à déprécier phase 3)
- [src/dashboard/email_login.py](src/dashboard/email_login.py) — magic link Stripe (à supprimer phase 3)
- [src/dashboard/routes.py](src/dashboard/routes.py) — wire des nouvelles routes + middleware
- [src/config.py](src/config.py) — variables `CLERK_*`, `BINDING_TOKEN_SECRET`
- [src/main.py](src/main.py) — register middlewares
