# Gary — Design System v3

**Status** : v3 (refonte complète, mai 2026). Remplace la v1 néo-brutaliste/scrapbook.
**Source de vérité** pour tokens, typo, composants et patterns. Toute surface (landing, dashboard, futurs assets) doit s'aligner ici.
**Showroom vivant** : [landing/design-system/v3/index.html](landing/design-system/v3/index.html).

## North star

Gary est un assistant qui touche à l'argent du freelance. Le design doit dire **rigueur, précision, modernité** sans devenir froid ni geek. Vibe de référence : **Raycast / Cron / Arc** — précis, lumineux, micro-détails très travaillés.

## Tokens

### Palette (OKLCH)

Toutes les couleurs en OKLCH. Aucun `#fff` ni `#000`. Neutres tintés vers la marque (chroma 0.004 à 0.025). Chroma réduite près des extrêmes.

```css
:root {
  /* Surfaces — warm neutrals (hint indigo / amber très subtil) */
  --bg:        oklch(98.5% 0.004 95);   /* fond global */
  --bg-2:      oklch(96% 0.006 95);     /* sections alternées, footer */
  --paper:     oklch(99.5% 0.002 95);   /* cards, panneaux flottants */

  /* Inks — légèrement teintés indigo (hue 265) pour cohérence avec accent autorité */
  --ink:       oklch(22% 0.025 265);    /* texte principal, headings */
  --ink-2:     oklch(45% 0.015 265);    /* body courant */
  --ink-3:     oklch(62% 0.012 265);    /* captions, métas */
  --ink-4:     oklch(78% 0.008 265);    /* placeholder, disabled */

  /* Hairlines */
  --line:      oklch(92% 0.006 200);    /* bordures par défaut */
  --line-2:    oklch(88% 0.008 200);    /* bordures plus marquées */

  /* Accent signature — Gary Mint */
  --mint:      oklch(60% 0.16 165);     /* CTA primaire, signal "validé" */
  --mint-deep: oklch(48% 0.15 165);     /* hover, active */
  --mint-soft: oklch(72% 0.13 165);     /* highlights, focus halo */
  --mint-tint: oklch(95% 0.04 165);     /* backgrounds doux (success states) */
  --mint-ink:  oklch(28% 0.08 165);     /* texte sur fond mint clair */

  /* Indigo — autorité, montants importants */
  --indigo:      oklch(38% 0.12 265);
  --indigo-deep: oklch(28% 0.10 265);
  --indigo-tint: oklch(94% 0.03 265);

  /* Status semantics */
  --good:      var(--mint);             /* on capitalise sur la signature */
  --good-tint: var(--mint-tint);
  --warn:      oklch(72% 0.14 75);      /* orange ambré */
  --warn-tint: oklch(95% 0.05 75);
  --bad:       oklch(58% 0.19 25);      /* rouge moderne (pas tomato) */
  --bad-tint:  oklch(95% 0.04 25);
  --info:      oklch(60% 0.14 230);     /* bleu froid précis */
  --info-tint: oklch(95% 0.04 230);

  /* Selection / focus */
  --selection-bg: oklch(85% 0.10 165);
  --selection-fg: var(--ink);
  --focus-ring:   oklch(60% 0.16 165 / 0.35);
}
```

### Typographie

Une seule famille (Geist) couvre tout, plus une mono pour les données. Hiérarchie par **poids** et **tracking**, pas par seconde famille (parti pris rigoriste, vibe Linear/Vercel/Arc).

| Rôle | Police | Poids | Source |
|---|---|---|---|
| Sans (UI, body, headings, display) | **Geist** | 400 / 500 / 600 / 700 / 800 / 900 | Google Fonts |
| Mono (data, code, montants, labels uppercase) | **Geist Mono** | 400 / 500 | Google Fonts |

**Banni** :
- Caveat (handwriting) — incompatible.
- Instrument Serif et autres serifs éditoriaux — un parti pris sans-serif assumé pour parler tech sans mélanger les voix.

**Échelle** (px, ratio ≥ 1.25, scale non-plate) :

```
12 / 14 / 16 / 19 / 24 / 30 / 38 / 48 / 60 / 76
```

| Token | Taille | Line-height | Weight | Usage |
|---|---|---|---|---|
| `--t-display-xl` | 76px | 1.05 | 800 | Hero brand, accroche unique |
| `--t-display-l` | 60px | 1.08 | 800 | Hero secondaire |
| `--t-display-m` | 48px | 1.1 | 700 | Section opener |
| `--t-h1` | 38px | 1.15 | 700 | Page title |
| `--t-h2` | 30px | 1.2 | 700 | Section title |
| `--t-h3` | 24px | 1.25 | 600 | Sub-section |
| `--t-h4` | 19px | 1.3 | 600 | Card title, list heading |
| `--t-lead` | 19px | 1.5 | 400 | Intro paragraph |
| `--t-body` | 16px | 1.55 | 400 | Body courant |
| `--t-sm` | 14px | 1.5 | 400 | Body dense, métas |
| `--t-xs` | 12px | 1.5 | 500 | Captions, labels |

**Tracking** :
- Display XL/L/M : `-0.045em` à `-0.04em` (le poids 800 + grande taille appelle un tracking serré).
- H1/H2 : `-0.025em`.
- H3/H4 : `-0.015em`.
- Body : `0`.
- Mono uppercase labels : `+0.06em`.

**Body line length** : max 65–75ch. Toujours appliqué au container, pas au body root.

### Spacing & rhythm

Base 4px. Tokens :

```
--s-1: 4px    --s-5: 24px
--s-2: 8px    --s-6: 32px
--s-3: 12px   --s-7: 48px
--s-4: 16px   --s-8: 64px
              --s-9: 96px
              --s-10: 128px
```

**Règle vivante** : pas de padding uniforme. Un hero respire (`--s-9` à `--s-10` vertical). Une row de table est dense (`--s-3` vertical). Un card breath au milieu (`--s-5`).

### Radius

```
--r-1:    6px    /* atomes : chips, pills, petits inputs */
--r-2:    10px   /* boutons, inputs */
--r-3:    16px   /* cards */
--r-4:    24px   /* panels, hero surfaces */
--r-pill: 999px  /* tags, status pills, avatar */
```

### Élévation (ombres soft réalistes, hue indigo subtil)

```css
--elev-1: 0 1px 2px oklch(22% 0.025 265 / 0.05),
          0 1px 1px oklch(22% 0.025 265 / 0.03);

--elev-2: 0 4px 8px -2px oklch(22% 0.025 265 / 0.06),
          0 1px 2px oklch(22% 0.025 265 / 0.04);

--elev-3: 0 12px 24px -8px oklch(22% 0.025 265 / 0.08),
          0 4px 8px -4px oklch(22% 0.025 265 / 0.04);

--elev-4: 0 32px 64px -16px oklch(22% 0.025 265 / 0.12),
          0 8px 16px -8px oklch(22% 0.025 265 / 0.06);
```

Hiérarchie visuelle principale : **hairlines tintées** (`--line`) + **ombres soft**. Pas d'ombres flat (banni avec la v1).

### Motion

```
--ease-out: cubic-bezier(0.22, 1, 0.36, 1);   /* ease-out-quart */
--ease-in:  cubic-bezier(0.64, 0, 0.78, 0);

--dur-1: 120ms   /* micro (color shift, focus halo) */
--dur-2: 200ms   /* UI (hover, expand) */
--dur-3: 400ms   /* entrées de scène */
```

**Règles** :
- Animer `transform` et `opacity`, pas `width/height/margin/padding`.
- Pas de bounce, pas d'élastique.
- `prefers-reduced-motion: reduce` → durations à 0 et seulement opacity.

## Mark

**Direction retenue** : *l'onde sonore.* Cinq barres rythmées en mint signature, hauteurs `12 / 24 / 36 / 20 / 8 px`, espacement `10 px`, radius `3 px`. ViewBox `64 × 64`.

**Justification** : Gary est voice-first. Le mark dit littéralement la promesse, sans métaphore : tu dictes, il écoute, il exécute. Plus expressif qu'un cercle ou qu'une lettre, et reconnaissable même à 16 px.

**Variantes livrées** ([landing/design-system/v3/](landing/design-system/v3/)) :

| Variante | Fichier | Usage |
|---|---|---|
| Mark seul, mint | `mark-gary.svg` | Favicon, app icon, avatar bot, hero stamp |
| Mark + wordmark "Gary" | `mark-gary-wordmark.svg` | Header landing, lockup signature |
| Mark monochrome (`currentColor`) | `mark-gary-mono.svg` | Footer, fond sombre, états désactivés |

**Pistes considérées et écartées** (archivées dans `landing/design-system/v3/_candidates/`) :
- Cercle avec notch (option A) : héritage abstrait du pebble v1, trop tributaire de l'ancien.
- Monogramme G en Geist Black (option B) : trop institutionnel, pas distinctif pour un produit voice-first.

## Composants (synthèse)

Détail visuel et code : voir [showroom](landing/design-system/v3/index.html) et [components.css](landing/design-system/v3/components.css).

| Composant | Variantes | États |
|---|---|---|
| **Button** | primary (mint), secondary (ghost ink hairline), tertiary (text + arrow), destructive | default, hover, active, focus, disabled, loading |
| **Input** | text, textarea, search, prefix/suffix | default, focus, error, disabled, with-help-text |
| **Select** | native styled (custom chevron) | id. |
| **Card** | feature, list-item, stat (sans hero-metric), inline callout | flat, raised (`--elev-2`) |
| **Toast / banner** | success, info, warn, error | inline, floating |
| **Pill / status** | live, pending, paid, draft, sent, error | id. |
| **Nav** | top (landing), sidebar (dashboard), breadcrumb mono | id. |
| **Loading** | spinner, skeleton, progress bar | id. |
| **Mark Gary** | full (mark + wordmark), mark seul, monochrome | id. |

## Bans (rappels)

À ne **jamais** réintroduire :

- **Side-stripe borders** (`border-left` ≥ 2px coloré). Si besoin de signaler un statut sur une row : background tint, leading icon, ou bordure complète.
- **Gradient text** (`background-clip: text`). Solid color + hiérarchie typo.
- **Glassmorphism décoratif**. Backdrop-blur seulement si fonctionnel (overlay sur photo).
- **Hero-metric template** (gros nombre + label + sub-stats + accent gradient). SaaS cliché.
- **Identical card grid** (3 ou 4 cards icon+title+text de même taille). Variation obligatoire (taille, asymétrie, ou abandon des cards).
- **Modal réflexe**. Inline ou progressive disclosure d'abord.
- **Em dashes** dans la copy. Virgule, deux-points, point.
- **Caveat / handwriting**.
- **Couleurs en hex** dans les tokens (toujours OKLCH).

## Surfaces & registre

| Surface | Path | Register | Color strategy par défaut |
|---|---|---|---|
| Landing one-pager | `landing/index.html` | brand | Restrained, moments Committed (hero) |
| Setup tutoriel | `landing/setup-railway/index.html` | brand (utilitaire) | Restrained |
| Dashboard | `dashboard-ui/` | product | Restrained strict |
| Showroom DS | `landing/design-system/v3/index.html` | (référence) | Restrained, exemples Committed |

## Évolution

Toute modification des tokens passe par ce fichier **et** par le showroom. Si un composant doit changer en prod (landing ou dashboard), on ajuste d'abord ici, on visualise dans le showroom, puis on propage.

L'archive de la v2 est conservée dans `landing/design-system/_archive-v2/` pour référence historique.
