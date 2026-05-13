# Calendar V1 — Plan d'implémentation

> Plan d'exécution issu de la session de grilling du 2026-05-11.
> Référence design : [2026-04-30-v2-gmail-calendar-spec.md](2026-04-30-v2-gmail-calendar-spec.md)
> Statut : **à implémenter**.

---

## Contexte

Premier morceau de la V2 Gmail+Calendar : on livre Calendar seul, Gmail viendra ensuite. Calendar aide le freelance à organiser son planning pro/perso : créer/modifier/supprimer des RDV à la voix ou au texte, voir ses prochains RDV, et recevoir un récap matinal qui croise agenda + Qonto.

**Hors scope V1** : envoi d'invitations attendees par défaut, vue dashboard, reminders inline Telegram, events récurrents, intégration WhatsApp.

---

## Décisions verrouillées

| # | Sujet | Décision |
|---|---|---|
| 1 | OAuth Google | Composio (free tier suffit jusqu'à ~114 clients) |
| 2 | Scope | Write + lecture prochains RDV. Pas de search avancée V1. |
| 3 | Confirmation | Toute écriture confirmée. Conversation pure, zéro bouton callback. |
| 4 | Multi-calendar | Default à l'onboarding. Override par RDV ("dans agenda Famille"). Conflict check sur **tous** les agendas. Si conflit → Gary avise, attend instruction free-form. |
| 5 | Ambiguïté | Gary demande confirmation, jamais d'écriture devinée. |
| 6 | Liaison Qonto | Pas de lien formel. Lookup clients Qonto/RAG pour enrichir titre+description si "avec ACME". Pas d'attendee par défaut. |
| 7 | Proactivité | Récap matinal 6h enrichi avec RDV du jour. Pas de reminders Gary (Google le fait nativement). |
| 8 | Accès beta | Ouvert à tous via `is_premium(tenant)` stub. Renommage `solo`/`pro` → `essentiel`/`premium`. |
| 9 | Connexion | Pendant l'onboarding, skippable. Webhook Composio pour la complétion. Push Telegram aux 3 testeurs actifs. |
| 10 | Timezone | Demandée à l'onboarding (pré-rempli depuis Google Calendar). Stockée sur `Tenant`, utilisée par tout Gary. |
| 11 | Dashboard | Pas d'intégration V1. |

---

## Architecture cible

```
Backend central (VPS)
+-- Composio SDK (gestion OAuth + tool calls Google Calendar)
+-- Webhook POST /webhooks/composio/connection-success
+-- Nouveau modèle GoogleConnection
+-- Colonne Tenant.timezone (nouvelle)
+-- Tools agent calendar_*
+-- Récap matinal étendu avec Calendar
+-- Bot Telegram : étape onboarding "google_pending" (skippable)
```

Composio Calendar utilise le scope `https://www.googleapis.com/auth/calendar` (full read/write, suffit pour lister les calendars à l'onboarding et créer/lire/modifier les events).

---

## Modèles & migrations DB

### Nouvelles tables

**`google_connections`**
```python
class GoogleConnection(Base):
    __tablename__ = "google_connections"
    tenant_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("tenants.id"), primary_key=True)
    composio_entity_id: Mapped[str] = mapped_column(String(255), unique=True)
    default_calendar_id: Mapped[str | None] = mapped_column(String(255), nullable=True)
    default_calendar_name: Mapped[str | None] = mapped_column(String(255), nullable=True)
    connected_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
```

Pas de stockage des tokens : Composio les garde.
Pas de `CalendarEventSnapshot` : on lit Google à la demande (décision Q6/Q11).

### Modifications de tables existantes

**`tenants`** :
- ajouter `timezone: Mapped[str]` (default `"Europe/Paris"`, NOT NULL)
- ajouter `onboarding_step` valeur : `"google_pending"` (entre `"qonto_connected"` et `"active"`)

**`subscriptions`** :
- migration de valeurs `plan` : `"solo"` → `"essentiel"`, `"pro"` → `"premium"`
- Migration des webhooks Stripe + price_ids dans `.env` (les nouveaux Stripe products doivent matcher)

### Alembic

Une seule révision : `add_calendar_v1.py`
- Crée `google_connections`
- Ajoute `tenants.timezone`
- Update `subscriptions.plan` valeurs (UPDATE conditional sur les 3 testeurs actifs)
- Pas de drop : on garde la backward compat le temps de migrer Stripe

---

## Implémentation par phases

### Phase 1 — Foundation (sans impact user)

**Files à créer** :
- `src/integrations/composio.py` — wrapper SDK Composio (init, auth-link generation, tool execution)
- `src/models/google_connection.py` — modèle GoogleConnection
- `alembic/versions/XXXX_calendar_v1.py` — migration
- `tests/test_composio_client.py` — tests du wrapper avec httpx mock

**Files à modifier** :
- `src/models/__init__.py` — export GoogleConnection
- `src/models/tenant.py` — ajouter colonne `timezone`
- `src/models/subscription.py` — commentaire des nouvelles valeurs valides
- `requirements.txt` ou `pyproject.toml` — ajouter `composio-core`
- `.env.example` — ajouter `COMPOSIO_API_KEY`, `COMPOSIO_WEBHOOK_SECRET`

**Env vars** :
- `COMPOSIO_API_KEY` — clé API Composio (à créer sur composio.dev)
- `COMPOSIO_WEBHOOK_SECRET` — HMAC secret pour valider les webhooks

**Test** : `pytest tests/test_composio_client.py` → wrapper init, génération auth URL, parsing response

---

### Phase 2 — Webhook Composio + flow d'onboarding

**Files à créer** :
- `src/dashboard/composio_webhooks.py` — route `POST /webhooks/composio/connection-success`
- `tests/test_composio_webhooks.py` — tests du webhook (HMAC, idempotence, état tenant)

**Files à modifier** :
- `src/main.py` — register le router webhooks
- `src/telegram/onboarding.py` — ajouter étape `google_pending` après `qonto_connected`
- `src/telegram/handlers.py` — handler pour les réponses post-OAuth ("connecté", choix calendar, timezone)
- `src/dashboard/auth.py` — pas modif, sessions inchangées

**Flow d'onboarding** :
1. User finit l'étape Qonto (existant). Tenant passe à `onboarding_step="qonto_connected"`.
2. Bot envoie : *"Qonto connecté. Tu veux brancher ton agenda Google pour que je gère aussi tes RDV ? Voici le lien : `[Composio OAuth URL]`. Ou tape 'passer' pour skip."*
3. **Path connect** :
   - User clique → OAuth Google → callback Composio → Composio fire notre webhook `POST /webhooks/composio/connection-success` avec `{tenant_id, composio_entity_id}` signé HMAC
   - Webhook : valide HMAC, crée `GoogleConnection(tenant_id, composio_entity_id, connected_at=now)`, passe `Tenant.onboarding_step` à `"google_connected"`, push Telegram via le bot : *"Connecté. Sur quel agenda j'écris par défaut ? `Yannick (primary)`, `Pro`, `Famille`, `Tâches`..."*
   - User répond ("Pro") → Gary appelle `calendar_set_default(name="Pro")` → résolution fuzzy → stocke `default_calendar_id`, `default_calendar_name`
   - Gary : *"OK. Quel fuseau horaire ? J'ai détecté `America/Guadeloupe` depuis ton agenda Google, je garde ?"*
   - User : "oui" → `Tenant.timezone = "America/Guadeloupe"` → `onboarding_step = "active"`
4. **Path skip** :
   - User : "passer" → Gary : *"OK, je note. Tu pourras connecter ton agenda plus tard avec `/calendar`."*
   - `Tenant.timezone` reste à valider → Gary demande *"Quel fuseau horaire tu utilises ? Par défaut `Europe/Paris`."* → user confirme/override
   - `onboarding_step = "active"`, pas de `GoogleConnection`

**Sécurité webhook** :
- Header `X-Composio-Signature: sha256=<hex>` calculé sur le body avec `COMPOSIO_WEBHOOK_SECRET`
- Reject si signature invalide
- Idempotent : si `GoogleConnection` existe déjà pour le tenant, juste update `connected_at` et reset `revoked_at`

**Tests** :
- `test_webhook_valid_hmac_creates_connection`
- `test_webhook_invalid_hmac_returns_401`
- `test_webhook_idempotent_on_replay`
- `test_onboarding_skip_path_sets_timezone_to_europe_paris`
- `test_onboarding_connect_path_stores_default_calendar_and_timezone`

---

### Phase 3 — Agent tools Calendar

**Files à créer** :
- `src/agent/tools/calendar.py` — les 7 tools
- `tests/test_agent_calendar_tools.py` — tests des tools avec Composio mock

**Files à modifier** :
- `src/agent/loop.py` — ajouter les tools dans `TOOLS`, dans `_WRITE_TOOLS` (pour les writes), et le dispatcher
- `src/agent/loop.py` — system prompt : ajouter section Calendar avec règles ("toujours confirmer avant écriture", "check freebusy avant create", "ambiguïté → demander", "timezone = tenant.timezone")

**Tools à exposer au LLM** :

| Tool | Description | Type |
|---|---|---|
| `calendar_list_calendars` | Liste les agendas du user. Sert à l'onboarding et aux overrides "dans agenda Famille". | Read |
| `calendar_set_default(calendar_id, name)` | Définit l'agenda par défaut. Onboarding seulement. | Internal write |
| `calendar_check_conflict(start, end, calendar_ids=None)` | Lance `freebusy.query` sur tous les calendars du user (ou ceux passés). Retourne la liste des events qui chevauchent. | Read |
| `calendar_create_event(title, start, end, description?, calendar_id?, all_day?)` | Crée un event. Si `calendar_id` non passé, utilise le default. | Write (confirmation obligatoire) |
| `calendar_update_event(event_id, calendar_id, **fields)` | Met à jour un event existant. | Write |
| `calendar_delete_event(event_id, calendar_id)` | Supprime un event. | Write |
| `calendar_list_events(start, end, calendar_id?)` | Liste les events sur une plage. Default : les 7 prochains jours sur tous les calendars. | Read |

**Comportements canoniques** (à mettre dans system prompt) :
- Avant tout `calendar_create_event` : appeler `calendar_check_conflict` d'abord. Si conflit → ne PAS créer, demander à l'user (créer quand même / décaler / annuler).
- Si user dit "avec [client]" et le client matche un client Qonto / RAG → enrichir le titre et la description avec ce que Gary sait du client (ex: factures impayées). Pas d'attendee.
- Durée par défaut si non précisée : 60 minutes.
- All-day si l'user dit "RDV jeudi" sans heure : Gary demande si all-day ou il faut une heure.
- Toujours utiliser `tenant.timezone` pour parser les dates relatives ("jeudi prochain 14h").

**Conflit avec `qonto_create_*`** : aucun, namespace `calendar_` séparé.

**Tests** :
- `test_create_event_calls_freebusy_first`
- `test_create_event_aborts_on_conflict`
- `test_update_event_requires_confirmation` (à travers _WRITE_TOOLS)
- `test_timezone_used_for_relative_dates`
- `test_list_events_default_7_day_window`

---

### Phase 4 — Récap matinal enrichi

**Files à modifier** :
- `src/dashboard/recap.py` (le module existant pour `monthly_recap_loop`) — ou créer un nouveau `src/dashboard/morning_recap.py` si pas déjà séparé
- `src/dashboard/cron.py` — ajouter ou étendre le cron 6h (UTC ou local ?)

**Cron** : déjà mention de `monthly_recap_loop` dans `cron.py`. Le **récap matinal quotidien** est nouveau — ajouter `daily_morning_recap_loop()` qui tourne tous les jours à 6h locale par tenant (donc 6h dans `tenant.timezone`).

**Logique du récap** (pour chaque tenant actif) :
1. Si `tenant.timezone` heure locale ≠ 6h → skip ce tenant pour cette itération
2. Sinon, construire le récap :
   - Section "Aujourd'hui" (depuis Calendar si connecté) : list events du jour, format `HH:MM Titre (calendar_name)`
   - Section Qonto : factures en retard, devis en attente depuis > 5j, devis approuvés sans facture
   - Section emails entrants : **V2 (Gmail pas encore livré)**
3. Skip envoi si toutes les sections sont vides

**Format du message Telegram** :
```
Bonjour ! Voici ton récap :

Aujourd'hui :
- 10:00 Call ACME (Pro)
- 14:00 Dentiste (perso)
- 18:00 Apéro Camille (perso)

Qonto :
- Facture F-2026-007 KSA : impayée, échéance hier
- Devis D-2026-004 FRANCE TELEVISIONS : pas de réponse depuis 8j
```

**Enrichissement Calendar↔Qonto** : pour chaque event où le titre matche un client Qonto, Gary peut ajouter une note (ex: *"note : facture FAC-009 ACME impayée depuis 3 semaines"*). Lookup limité — pas de cascade infinie.

**Tests** :
- `test_morning_recap_skips_when_no_news`
- `test_morning_recap_includes_today_events_when_calendar_connected`
- `test_morning_recap_handles_calendar_disconnected_gracefully`
- `test_morning_recap_uses_tenant_timezone_for_6am_check`

---

### Phase 5 — Stub Premium gating

**Files à créer** :
- `src/access.py` — fonctions `is_premium(tenant: Tenant) -> bool` et `requires_premium(feature: str)` décorateur ou utility

**Files à modifier** :
- `src/agent/loop.py` — avant appel des tools `calendar_*`, vérifier `is_premium(tenant)`. Si False → réponse Gary *"Calendar fait partie du palier Premium. Tape /upgrade pour activer."*

**Implémentation V1 du stub** :
```python
BETA_TESTERS = {
    uuid.UUID("6cfeafb7-fcf6-496b-9ac9-4536ca640bc9"),  # Yannick
    uuid.UUID("65748b9a-22d8-447b-aa60-d51b1ded749d"),  # Jessica
    uuid.UUID("31cd3b1d-1822-4b6b-b455-57c0240b35dd"),  # Yarma
}

def is_premium(tenant_id: uuid.UUID) -> bool:
    if tenant_id in BETA_TESTERS:
        return True
    # post-beta: check subscriptions.plan == "premium"
    return False
```

À la fin de la beta, remplacer la check `BETA_TESTERS` par la vraie query `Subscription.plan == "premium"`.

**Tests** :
- `test_is_premium_for_beta_tester_returns_true`
- `test_is_premium_for_unknown_tenant_returns_false`

---

### Phase 6 — Migration des testeurs existants

Les 3 testeurs (Yannick, Jessica, Yarma) sont déjà `onboarding_step="active"`. On les pousse à se connecter via un message Telegram one-shot.

**Files à créer** :
- `scripts/push_calendar_onboarding.py` — script one-shot qui, pour chaque testeur :
  - Génère l'URL OAuth Composio
  - Envoie un message Telegram : *"Hey, Gary gère maintenant ton agenda Google. Connecte-le ici : `[lien]`. Ou tape 'plus tard' si tu veux passer."*
  - Pas de blocage de l'usage Qonto

**Files à modifier** :
- `src/telegram/handlers.py` — handler `"connecte mon agenda"` / `/calendar` qui re-trigger la même proposition pour les actifs sans `GoogleConnection`

**Quand pousser** : juste après le déploiement de Phase 2 (webhook + onboarding) et de Phase 3 (tools). Manuellement, en exécutant `python scripts/push_calendar_onboarding.py`.

---

## Ordre d'exécution et PRs

| PR | Phase | Contenu | Bloque |
|---|---|---|---|
| #N+1 | 1 | Foundation : SDK, modèle, migration | — |
| #N+2 | 2 | Webhook + onboarding flow | dépend de #N+1 |
| #N+3 | 3 | Agent tools | dépend de #N+1, indépendant de #N+2 |
| #N+4 | 4 | Récap matinal | dépend de #N+3 |
| #N+5 | 5 | Stub Premium gating | dépend de #N+3 |
| (script) | 6 | Push aux testeurs | dépend de #N+2 et #N+3 |

**Suggestion** : merger #N+1 → déployer → #N+2 + #N+3 ensemble → déployer → tester avec un compte de test Composio → #N+4 + #N+5 → push aux 3 testeurs (Phase 6).

---

## Setup Composio (côté humain)

À faire avant le merge de Phase 1 :

1. Créer un compte sur [composio.dev](https://composio.dev/)
2. Créer une application (nom : "Gary")
3. Activer l'intégration "Google Calendar"
4. Récupérer `COMPOSIO_API_KEY` → mettre dans `.env` du VPS
5. Créer un secret webhook → mettre dans `COMPOSIO_WEBHOOK_SECRET` du VPS
6. Configurer le webhook URL côté Composio : `https://bot.yannick.tech/webhooks/composio/connection-success`

---

## Risques identifiés

| Risque | Mitigation |
|---|---|
| Composio change pricing | Free tier couvre 114 clients. Wrapper dans `src/integrations/composio.py` isole le SDK — migration future vers OAuth direct localisée |
| User révoque Calendar côté Google | Composio renvoie une erreur de token. Gary détecte, met `GoogleConnection.revoked_at`, reproduit le flow connect |
| Webhook Composio lost / failed | Idempotent. Tenant peut re-cliquer le même OAuth link → webhook refire, on update |
| Timezone confusion ("RDV jeudi 14h" en Guadeloupe vs Paris) | Demandée explicitement à l'onboarding. Affichée dans les recap. |
| LLM hallucine une création d'event sans confirmation | `_WRITE_TOOLS` enforcement déjà en place pour Qonto, on l'étend à `calendar_create_event`, `calendar_update_event`, `calendar_delete_event` |
| Récap matinal devient bruyant | Skip envoi si toutes sections vides. Une seule fois par jour. |

---

## Vérification end-to-end

Après déploiement complet :

1. Sur un compte de test (créer un 4e tenant si besoin) :
   - Faire l'onboarding → choisir "connecter Calendar" → OAuth → vérifier que le webhook créé la `GoogleConnection`
   - Vérifier que le bot demande l'agenda par défaut et le timezone
   - `Tenant.onboarding_step == "active"` à la fin

2. Tests des tools :
   - "RDV demain 14h avec ACME pour discuter du devis" → Gary check freebusy → propose la confirmation → user "ok" → event créé sur Google Calendar avec titre enrichi
   - "RDV jeudi 10h" alors qu'un event existe déjà → Gary annonce le conflit → user "décale à 11h" → event créé à 11h
   - "Annule mon RDV de demain 14h" → Gary check, propose la confirmation → user "oui" → event supprimé
   - "Mes RDV de la semaine" → Gary list 7 prochains jours, format `JJ/MM HH:MM Titre (calendar)`
   - "Ajoute un RDV jeudi 14h dans agenda Famille" → Gary utilise l'agenda "Famille" pas le default

3. Récap matinal :
   - Avancer le clock du tenant à 6h locale (test) → cron déclenche → message reçu sur Telegram avec section Aujourd'hui peuplée
   - Si journée vide ET pas de news Qonto → pas de message envoyé

4. Migration des testeurs existants (Phase 6) :
   - Exécuter `python scripts/push_calendar_onboarding.py` → les 3 testeurs reçoivent le message Telegram
   - Yannick clique, fait l'OAuth → `GoogleConnection` créée pour lui

---

## Hors scope rappel (V2+)

- Search avancée (events par client, par mot-clé)
- Recurring events
- Vue Calendar dans le dashboard
- Reminders inline Telegram (Google le fait déjà)
- Auto-attendees (envoyer l'invitation au client)
- Liaison automatique event ↔ Qonto client (metadata)
- Gmail (séparé, prochain morceau de V2)
