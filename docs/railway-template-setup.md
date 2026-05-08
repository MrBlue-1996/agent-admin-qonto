# Configurer le template Railway du proxy Qonto

## Pourquoi ce guide

Le proxy par client est déployé sur Railway via un template "1-clic". Quand un nouveau client paie, le bot Telegram lui envoie un lien Railway pré-rempli. Ce lien doit pointer sur un **template correctement configuré** sur Railway, sinon le déploiement échoue (mauvais Dockerfile, variables d'environnement manquantes).

Ce guide explique comment créer ou recréer le template proprement, et comment mettre à jour la prod après.

## Pré-requis

- Un compte Railway propriétaire du projet (railway.com)
- Accès SSH au VPS de production (`root@187.77.219.70`)
- Le repo `yarma-tech/agent-admin-qonto` doit être connecté à ton compte Railway (Settings → Integrations → GitHub)

## Étape 1 — Créer un nouveau projet Railway pour servir de "modèle"

Le template Railway se génère à partir d'un projet existant qui sert de modèle. On en crée un propre.

1. Sur railway.com, clique sur **New Project**
2. Choisis **Deploy from GitHub repo**
3. Sélectionne `yarma-tech/agent-admin-qonto`
4. Railway va commencer à builder ; **ignore le build pour l'instant**, on va d'abord régler la config

## Étape 2 — Régler le Root Directory sur `proxy`

C'est l'étape la plus importante. Sans ça, Railway prend le Dockerfile racine (le serveur central) au lieu du Dockerfile du proxy.

1. Dans le projet, clique sur le service qui vient d'être créé
2. Onglet **Settings**
3. Section **Source** → **Root Directory** → tape `proxy` (sans slash devant ni derrière)
4. Sauvegarde

Une fois fait, Railway va re-builder en utilisant `proxy/Dockerfile` et `proxy/railway.json`.

## Étape 3 — Déclarer les 4 variables d'environnement

C'est l'autre étape critique. Le template doit connaître les 4 variables que le client (ou le serveur central) va remplir.

1. Onglet **Variables** du service
2. Clique sur **New Variable** et ajoute les 4 variables suivantes :

| Nom | Description (à mettre dans le champ description Railway) | Valeur initiale |
|---|---|---|
| `SHARED_TOKEN` | Token d'authentification entre proxy et serveur central. Pré-rempli automatiquement par le bot Telegram. | (laisser vide ; sera fourni dans l'URL) |
| `CENTRAL_WS_URL` | URL WebSocket du serveur central. Pré-rempli automatiquement par le bot Telegram. | (laisser vide ; sera fourni dans l'URL) |
| `QONTO_ORGANIZATION_SLUG` | Slug d'organisation Qonto. À récupérer dans Qonto → Paramètres → Intégrations & API. | (laisser vide ; le client remplit) |
| `QONTO_SECRET_KEY` | Clé API secrète Qonto. Visible une seule fois lors de la création — copie-la. | (laisser vide ; le client remplit) |

**Important** : les 4 variables doivent être présentes pour que Railway les affiche au client lors du déploiement.

## Étape 4 — Vérifier que le service tourne

1. Onglet **Deployments** du service
2. Le dernier build doit être en succès (logo vert)
3. Clique sur le déploiement → onglet **Logs** ; tu dois voir :
   ```
   Uvicorn running on http://0.0.0.0:8080
   ```
   (port 8080, pas 8000 — ça confirme que c'est le bon Dockerfile)

Si le service crash parce qu'il manque les valeurs des variables Qonto, c'est NORMAL pour ce projet "modèle". On l'utilise juste pour générer le template, il ne doit pas tourner en prod.

## Étape 5 — Générer le template

1. Onglet **Settings** du projet (pas du service)
2. Section **Template** → **Generate Template**
3. Railway te propose de configurer chaque variable :
   - Pour `SHARED_TOKEN` et `CENTRAL_WS_URL` : laisse-les vides, marque-les comme "User Provided" (le client / l'URL fournit la valeur)
   - Pour `QONTO_ORGANIZATION_SLUG` et `QONTO_SECRET_KEY` : marque-les comme "User Provided" aussi, avec une description claire pour le client (où trouver la valeur dans Qonto)
4. Donne un nom au template (ex: "Agent Qonto Proxy")
5. Publie le template
6. **Copie l'URL du template** (format : `https://railway.com/deploy/abc123XY` ou `https://railway.com/template/abc123XY`)

## Étape 6 — Mettre à jour la prod

Mettre à jour `RAILWAY_TEMPLATE_URL` sur le VPS pour pointer vers ce nouveau template.

Sur ta machine, ouvre un terminal :

```
ssh root@187.77.219.70
```

Une fois connecté au VPS :

```
cd /opt/agent-qonto
```

```
nano .env
```

Cherche la ligne `RAILWAY_TEMPLATE_URL=...` et remplace par l'URL copiée à l'étape 5. Enregistre et quitte (Ctrl+O puis Ctrl+X).

Recrée le conteneur pour que Docker relise le `.env` (un simple `restart` ne suffit pas) :

```
docker compose up -d app
```

Vérifie que le service est sain :

```
docker compose ps
```

```
docker compose logs app --tail=30
```

## Étape 7 — Tester en bout en bout

Idéalement avec un compte de test, sinon directement avec ton premier client :

1. Le client tape `/start` au bot Telegram (ou clique sur le lien Stripe pour payer)
2. Après paiement, le bot envoie le bouton "Déployer mon proxy Qonto"
3. Le client clique → Railway l'amène sur la page de déploiement
4. Le client doit voir un formulaire avec **les 4 variables** :
   - `SHARED_TOKEN` : pré-rempli (lecture seule ou non)
   - `CENTRAL_WS_URL` : pré-rempli (lecture seule ou non)
   - `QONTO_ORGANIZATION_SLUG` : vide, le client remplit
   - `QONTO_SECRET_KEY` : vide, le client remplit
5. Le client clique "Deploy"
6. Railway build sur `proxy/Dockerfile` (port 8080)
7. Le proxy se connecte au WS du serveur central
8. Le bot Telegram envoie automatiquement "Connecté ! Ton proxy Qonto est opérationnel."

## Vérifier côté serveur central

Sur le VPS, après que le client a déployé :

```
ssh root@187.77.219.70 "cd /opt/agent-qonto && docker compose logs app --tail=50 | grep proxy"
```

Tu dois voir une ligne du genre `proxy connection established for tenant {uuid}`.

Côté DB :

```
ssh root@187.77.219.70 "cd /opt/agent-qonto && docker compose exec -T postgres psql -U agent_qonto -d agent_qonto -c 'SELECT tenant_id, is_connected FROM proxy_connections;'"
```

`is_connected` doit être `t` (true) pour le tenant du nouveau client.

## Si quelque chose foire

| Symptôme | Cause probable | Fix |
|---|---|---|
| Build utilise `alembic/` et port 8000 | Root Directory pas set à `proxy` | Étape 2 : modifier le Root Directory du service du template, puis re-générer le template |
| Variables QONTO pas demandées au client | Variables pas déclarées dans le template | Étape 3 : ajouter les 4 variables dans le service modèle, puis re-générer |
| `SHARED_TOKEN` vide dans Railway après déploiement | Le template n'a pas la variable déclarée | Pareil — étape 3 |
| Le bot envoie une URL Railway 404 | `RAILWAY_TEMPLATE_URL` mal mis à jour sur le VPS | Étape 6 : vérifier le `.env` et faire `up -d` |
| `docker compose restart` n'a rien changé | `restart` ne relit pas `.env` | Toujours utiliser `docker compose up -d` après modif `.env` |
