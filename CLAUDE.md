# Notes pour Claude Code

## Communication

Toujours parler en termes simples, sans jargon technique, sauf si l'utilisateur le demande explicitement. Privilegier des mots du quotidien pour expliquer ce qui se passe.

## Structure du code

Carte des dossiers de `src/` et schema de la base : `docs/STRUCTURE.md`. Le *pourquoi* produit (decisions, business, securite) : `ARCHITECTURE.md`.

## Avant de commiter du Python (obligatoire)

Avant **tout** commit qui touche un fichier `.py` sous `src/` ou `tests/`, lancer dans cet ordre :

```
ruff format src/ tests/
ruff check --fix src/ tests/
```

Ne commiter que si les deux ressortent propres. Raison : la CI a une etape `ruff format --check` qui casse le job **Lint** si un fichier n'est pas formate — et le deploiement VPS est bloque tant que Lint est rouge (voir `deploy.yml`). Un commit non formate = prod qui ne se met plus a jour.

La version de ruff est figee dans `pyproject.toml` (`ruff==0.15.12`) pour que le resultat local soit identique a la CI. Utiliser cette meme version en local.

## Architecture deploiement

Ce repo contient **deux services** qui se deploient differemment :

| Service | Hebergement | Code | Auto-deploy ? |
|---------|-------------|------|---------------|
| Serveur central (FastAPI + Telegram bot + WS server) | VPS Hotsinger `bot.yannick.tech` (187.77.219.70) | `src/` + racine `Dockerfile` | **OUI**, sur push to main si **Lint** est vert |
| Proxy par client (WS client + Qonto API) | Railway (`asia-southeast1`) | `proxy/src/` + `proxy/Dockerfile` | OUI, sur push to main |

## Deploiement du serveur central (VPS)

**Tout push sur `main` deploie automatiquement le VPS** via `.github/workflows/deploy.yml`. **Verrou bloquant** : le job CI **Lint** doit etre vert, sinon le deploiement ne part jamais et la prod reste en retard. (Le job Test n'est volontairement PAS un verrou — voir le commentaire dans `deploy.yml`.)

**Toujours apres un `git push origin main`** : verifier que la prod a bien suivi avant de declarer un fix "deploye".

```
gh run list --limit 3
```

```
ssh root@187.77.219.70 "cd /opt/agent-qonto && git rev-parse HEAD"
```

Comparer ce HEAD avec `git rev-parse origin/main`. Si le VPS est en retard alors que le push a reussi, c'est presque toujours parce que **Lint est rouge** (`gh run view <id>` pour confirmer). Une fois Lint vert, le deploiement repart au push suivant, ou se relance a la main via `gh workflow run "Deploy to VPS"`.

**Deploiement manuel d'urgence** (uniquement si le pipeline CI/Deploy est casse) :

```
ssh root@187.77.219.70 "cd /opt/agent-qonto && git fetch && git checkout main && git pull && docker compose build app && docker compose up -d app"
```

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

## Design tokens

### Couleurs

| Token       | Hex        | Usage                                                      |
|-------------|------------|------------------------------------------------------------|
| `--bg`      | `#fbfaf6`  | Fond principal — near-white tiède                          |
| `--bg-2`    | `#f3f1ea`  | Fond secondaire (zones, chat)                              |
| `--paper`   | `#ffffff`  | Fond cartes/inputs                                         |
| `--ink`     | `#0d1b2a`  | Encre — texte, contours, ombres                            |
| `--ink-2`   | `#2c3a4b`  | Texte secondaire                                           |
| `--ink-3`   | `#6a7280`  | Texte tertiaire                                            |
| `--warm`    | `#e23a72`  | **Framboise** — accent éditorial, statuts                  |
| `--warm-2`  | `#ffd23f`  | Jaune — surligné, accents chaleureux                       |
| `--cool`    | `#2b6cff`  | **Bleu électrique** — actions principales, primary         |
| `--cool-2`  | `#7a5cff`  | Violet — accent secondaire occasionnel                     |
| `--good`    | `#1fb46a`  | Vert — succès / payé                                       |
| `--bad`     | `#e23a3a`  | Rouge — erreur                                             |

**Règles sémantiques**
- **Bleu (`--cool`)** = action engageante (CTA primaire, "Envoyer le devis", "Confirmer")
- **Framboise (`--warm`)** = accent éditorial, état "en attente"
- **Jaune (`--warm-2`)** = surligné de mots-clés, sticker brouillon
- **Encre (`--ink`)** = texte + tous les contours

### Typographie
- **Display / titres** : `Geist`, weight 700–800, letter-spacing négatif (-0.025em à -0.04em), line-height serré (0.94 à 1.1).
- **UI / corps** : `Geist`, weight 400–600.
- **Mono** : `Geist Mono`, pour numéros de devis, IDs, métadata, eyebrows.
- **Manuscrit** : `Caveat`, weight 500–700, pour numéros de section, citations vocales, accents chaleureux. Indispensable au ton.
- Pas de serif éditoriale — le mix sketch + sans gras serré est la signature.

### Géométrie
- `--stroke: 1.25px` — épaisseur unique de contour, partout.
- Border-radius : `8 / 14 / 20 / 28 / 999` (token `--r-1` à `--r-4` + pill).
- **Ombres solides décalées (style sticker)** :
  - `--shadow-1: 4px 4px 0 var(--ink)`
  - `--shadow-2: 6px 6px 0 var(--ink)`
  - Pas de drop-shadow flou. Jamais.

### Détails identitaires
- **Pebble (mascotte)** : forme organique CSS (`border-radius: 60% 50% 55% 65% / 55% 60% 50% 65%`), fond jaune, deux yeux + sourire. Inclinée -4°. Voir CSS `.pebble`.
- **Stickers** : pill avec contour 1.25px + ombre solide, légèrement rotés (-2° / +1.5°). `white-space: nowrap` pour éviter de wrap.
- **Scribble** : SVG path manuscrit sous certains mots du hero. Trait `stroke-width: 2.5`, couleur encre.
- **Surligné jaune** : `linear-gradient(transparent 70%, var(--warm-2) 70%)` sur les mots clés des titres.
- **Trame de points** : fond fixe en `radial-gradient` 22px pour la texture papier.


## Composants à recréer

### Boutons (`.btn`)
- Pill 999px, padding 12×20, fond papier, contour ink 1.25px, ombre 4×4 ink.
- Hover : translate(-1px,-1px) + ombre 5×5. Active : translate(2px,2px) + ombre 1×1.
- Variantes : `.primary` (bleu), `.warm` (framboise), `.ink` (encre), `.ghost` (transparent), `.sm`, `.lg`.

### Cartes (`.card`, `.step`, `.setup-card`, `.price-card`)
- Fond papier (ou aplat de couleur), contour 1.25px ink, radius 20–28, ombre solide 4×4 ou 6×6.
- Légère rotation aléatoire (-0.7° à +0.5°) sur les grilles pour le côté sketch.

### Bulles de chat (`.b`, `.bubble`)
- Border 1.25px ink, radius 22 (ou 16 mobile). Coin tronqué côté origine (5px).
- "Them" : papier. "Me" : ink + ombre framboise.
- Bulle vocale : play button + waveform en barres + durée mono.

### Inputs / checkbox / segmented
Voir `Design System v2.html` — tous suivent la même grammaire (contour 1.25px, ombre solide).

### Mini-devis
Carte papier avec en-tête mono, lignes, total séparé par bordure dashed/solid. Total en serif gras.

