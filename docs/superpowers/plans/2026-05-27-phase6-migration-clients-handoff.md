# Handoff — Phase 6 : migrer les clients existants vers OAuth

> Document de reprise pour une **nouvelle session**. Phase 6 = faire passer les
> clients déjà actifs (encore sur l'ancien système **proxy**) vers la connexion
> **OAuth Qonto**. Tout le reste (Phases 0→5 et 7) est **livré et déployé en
> production**. Historique complet :
> [`2026-05-26-qonto-oauth-migration-handoff.md`](./2026-05-26-qonto-oauth-migration-handoff.md).

Date : 2026-05-27.

---

## 1. État actuel (après déploiement du 2026-05-27)

- **Prod = `origin/main` = commit `f2f8f72`** (déployé **manuellement** sur le VPS).
- **Base de prod en version de migration `019`** (018 + 019 appliquées et vérifiées).
- **`.env` de prod** : réorganisé + commenté. `QONTO_ENCRYPTION_KEY` **générée** ;
  `QONTO_OAUTH_CLIENT_ID` / `QONTO_OAUTH_CLIENT_SECRET` **renseignés** (app Qonto de
  **production**) ; `QONTO_OAUTH_REDIRECT_URI = https://bot.yannick.tech/oauth/qonto/callback`
  (confirmé identique côté Qonto). **Ne jamais committer le `.env`** ; secrets posés
  directement sur le VPS.
- **Sauvegarde DB** prise avant migration : `/opt/agent-qonto/db-backup-20260527-112049.sql`.
- **Bot en ligne** : webhook Telegram réenregistré ; dashboard et route OAuth répondent (HTTP 200).
- **Dual-path actif** : les clients encore sur **proxy continuent de fonctionner** ;
  OAuth s'ajoute sans rien casser. Le **proxy Railway reste déployé** pendant toute la Phase 6.
- **Différé / gaté** : Task 4.2 (login *pur* « Se connecter avec Qonto ») reste **différée** ;
  Phase 8 (éteindre Railway) reste **gatée** — séparée et destructive, **ne pas y toucher**.

---

## 2. Objectif de la Phase 6

Faire en sorte que **chaque tenant actif possède un token OAuth** (ligne dans
`qonto_oauth_tokens`), en lui envoyant le lien « Se connecter avec Qonto ».

**Verrou de sortie (= condition pour déclencher la Phase 8)** : **0 tenant actif sans
token OAuth.** « Actif » = abonnement Stripe au statut `active`.

C'est de l'**opérationnel** : ça implique de **contacter de vrais clients**.
➜ **Toujours obtenir l'accord explicite du propriétaire avant d'envoyer quoi que ce soit.**

---

## 3. Outils déjà en place

### a. Voir qui est migré / à migrer (lecture seule, ne touche rien)
`scripts/phase6_migration_status.py` (logique testée dans `src/qonto/migration_status.py`,
tests `tests/test_qonto_migration_status.py`) classe chaque tenant :
`migré` (token OAuth) / `à migrer` (proxy mais pas d'OAuth) / `sans connexion`, et indique
si le verrou Phase 8 est ouvert.

Lancer sur le VPS :
```
ssh root@187.77.219.70 "cd /opt/agent-qonto && docker compose run --rm app python -m scripts.phase6_migration_status"
```
**Note image** : `scripts/` n'est inclus dans l'image qu'**après un `docker compose build app`**
intégrant le commit qui ajoute `COPY scripts/` au `Dockerfile` (présent dans ce même lot, **pas
encore reconstruit en prod**). Tant que l'image n'est pas reconstruite, monter le dossier à la volée :
```
ssh root@187.77.219.70 "cd /opt/agent-qonto && docker compose run --rm -v /opt/agent-qonto/scripts:/app/scripts app python -m scripts.phase6_migration_status"
```

### b. Générer un lien de connexion
`create_connect_link(db, tenant_id)` — `src/qonto/routes.py:74` — renvoie un `tk` à usage
unique (valide **7 jours**). Lien à ouvrir par le client :
`https://bot.yannick.tech/oauth/qonto/start?tk=<tk>`.

### c. Envoyer le lien sur Telegram
`send_connect_qonto_message(bot, session, tenant_id, chat_id)` — `src/telegram/onboarding.py:52` —
construit le message + bouton « Connecter mon compte Qonto » et l'envoie au chat.
`chat_id` = `User.telegram_user_id` du tenant. (`build_connect_qonto_message`, ligne 35,
renvoie juste texte+bouton si on veut composer autrement.)

---

## 4. Déroulé proposé

1. **Lister** les tenants `à migrer` **actifs** (vue §3a) — noter nom + `telegram_user_id`.
2. **Avec le propriétaire**, envoyer le lien à chaque client :
   - Voie simple : un petit script `scripts/phase6_send_connect_links.py` qui, pour chaque
     tenant actif sans OAuth ayant un `telegram_user_id`, appelle `send_connect_qonto_message`.
     **Mode `--dry-run` d'abord** (lister qui serait contacté, sans rien envoyer), puis envoi
     réel **après validation explicite**. (Construire un `Bot` depuis `settings.telegram_bot_token`.)
   - Le client clique → autorise chez Qonto → token stocké → il passe en `migré`.
3. **Suivre** : relancer la vue §3a jusqu'à « **Verrou Phase 8 : OUVERT** » (0 actif sans OAuth).

---

## 5. Garde-fous (importants)

- **Ne contacter aucun client sans l'accord explicite du propriétaire.** Dry-run d'abord.
- **Ne pas éteindre Railway (Phase 8)** : gaté (0 actif sans OAuth + plus de trafic proxy +
  sauvegarde DB) et destructif. Hors périmètre Phase 6.
- **Ne pas committer le `.env`.** Les identifiants Qonto restent uniquement sur le VPS.
- **Task 4.2** (login *pur*) reste **différée** (dépend de la validation « risk #1 » — voir
  l'ancien handoff §4).
- **Déploiement VPS toujours manuel** : `git pull && docker compose build app && docker compose up -d app`
  (puis `alembic upgrade head` si nouvelles migrations). Le push sur `main` ne déploie **pas** le serveur central.

---

## 6. Opérer en prod (rappels)

- Diagnostic : `ssh root@187.77.219.70 "cd /opt/agent-qonto && docker compose ps"` puis
  `... docker compose logs app --tail=50`.
- Script ponctuel : `docker compose run --rm app python -m scripts.<nom>` (image reconstruite incluant `scripts/`).
- Migrations : `docker compose run --rm app alembic current` / `... alembic upgrade head`.

---

## 7. Message de reprise (à coller dans la nouvelle session)

> Reprends la migration Qonto OAuth — **Phase 6** (migrer les clients existants).
> Tout est déjà **déployé en prod** (`main` = `f2f8f72`, base en `019`, bot en ligne).
> Lis `docs/superpowers/plans/2026-05-27-phase6-migration-clients-handoff.md`.
> Commence par me montrer l'état réel : lance la **vue de suivi** sur le VPS
> (`scripts/phase6_migration_status.py`) pour voir qui est `migré` vs `à migrer`.
> Ensuite propose comment envoyer le lien « Se connecter avec Qonto » aux clients actifs
> encore sur proxy (via `send_connect_qonto_message`), **avec un dry-run d'abord**.
> **N'envoie rien aux clients sans mon accord explicite, n'éteins pas Railway (Phase 8),
> ne touche pas au `.env`.**
