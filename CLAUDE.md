# Notes pour Claude Code

## Communication

Toujours parler en termes simples, sans jargon technique, sauf si l'utilisateur le demande explicitement. Privilegier des mots du quotidien pour expliquer ce qui se passe.

## Architecture deploiement

Ce repo contient **deux services** qui se deploient differemment :

| Service | Hebergement | Code | Auto-deploy ? |
|---------|-------------|------|---------------|
| Serveur central (FastAPI + Telegram bot + WS server) | VPS Hotsinger `bot.yannick.tech` (187.77.219.70) | `src/` + racine `Dockerfile` | **NON, manuel** |
| Proxy par client (WS client + Qonto API) | Railway (`asia-southeast1`) | `proxy/src/` + `proxy/Dockerfile` | OUI, sur push to main |

## Deploiement du serveur central (VPS)

**Le push sur main ne deploie PAS le VPS.** C'est manuel :

```
ssh root@187.77.219.70 "cd /opt/agent-qonto && git fetch && git checkout main && git pull && docker compose build app && docker compose up -d app"
```

**Apres tout `git push origin main`** : verifier l'etat du VPS avant de declarer un fix "deploye" :

```
ssh root@187.77.219.70 "cd /opt/agent-qonto && git rev-parse HEAD"
```

Comparer avec `git rev-parse origin/main`. Si divergence, deployer.

## Diagnostic prod (premier reflexe)

Quand un bug est rapporte sur le bot en prod :

1. `ssh root@187.77.219.70 "cd /opt/agent-qonto && git log -1"` — verifier que le code prod = main
2. `ssh root@187.77.219.70 "cd /opt/agent-qonto && docker compose ps"` — verifier que les services tournent
3. `ssh root@187.77.219.70 "cd /opt/agent-qonto && docker compose logs app --tail=50"` — voir les erreurs recentes
4. Verifier l'etat WebSocket : `docker compose logs caddy --since=10m | grep '/ws/'` cote VPS, et logs Railway cote proxy

## Infos prod

- Domaine bot : `bot.yannick.tech`
- Bot Telegram : `@mon_agent_qonto_bot`
- Stack VPS : Caddy + FastAPI + Postgres (pgvector) + Redis (via docker compose)
- DB : table `proxy_connections` pour l'etat des WS proxy

## Backlog d'idees

Quand l'utilisateur me lance une idee en passant ("note ca quelque part", "ajoute au backlog"), je l'ajoute dans `BACKLOG.md` au format `- [B-XXX] (YYYY-MM-DD) idee`. L'ID = max existant + 1, sur 3 chiffres (je dois lire le fichier pour le calculer avant d'ecrire).

**Pour deplacer une idee vers un PRD :** j'utilise toujours `python scripts/move_from_backlog.py B-XXX docs/superpowers/specs/foo.md`. Jamais d'edition a la main de `BACKLOG.md` pour supprimer une idee — le script garantit que l'extraction et la suppression vont ensemble. Apres le deplacement, j'edite le PRD pour fondre le TODO dans la bonne section.
