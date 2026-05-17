# Gary — Product brief

## Identity

**Name** : Gary.
**Public-facing** : "Gary" est l'agent IA, pas l'entreprise. Le sous-titre récurrent : *Votre assistant Qonto, 24/7.*
**Not** : KARATA est juste un user/operator dans le système, jamais utilisé en marketing.

## Users

Freelances français qui facturent via Qonto Business. Profil typique :
- Graphistes, monteurs vidéo, devs, consultants, créatifs, traducteurs : **non-tech ou semi-tech**.
- Solo (pas d'équipe), facturent à des clients récurrents (5 à 30 clients actifs).
- Volume : 5 à 40 documents Qonto / mois (devis + factures).
- Chronique du métier : pas de temps pour la facturation, mémo vocal entre deux missions, déteste retaper les mêmes infos client.
- Sont sur Telegram (déjà installé, intuitif) et utilisent leur smartphone autant que leur ordi.

**Promesse vécue** : *"Je dicte, c'est fait."* Voice-first, confirmation explicite avant chaque écriture Qonto, mémoire business par client (RAG par tenant).

## Register

`brand+product`

Le système couvre deux registres qui partagent les mêmes tokens :
- **Brand** : landing one-pager (`landing/index.html`), tutoriel onboarding (`landing/setup-railway/`), futurs assets marketing.
- **Product** : dashboard (`dashboard-ui/`, V2+), interfaces de feedback dans Telegram (cards de confirmation, états).

Ne jamais collapser les deux : un hero marketing peut être Committed/Drenched, un dashboard reste Restrained.

## Brand

**Nature** : assistant calme et précis. Pas un copilote bavard, pas un majordome obséquieux. Plus proche d'un comptable très pro qui ne te juge pas.

**Trois mots de marque** :
- **Précis** — chaque montant est exact, chaque action confirmée avant exécution.
- **Discret** — Gary ne s'impose pas. Il agit quand on lui parle, sinon il reste là.
- **Humain** — l'écriture, les confirmations, les erreurs sont en français de tous les jours, jamais en jargon.

## Tone

Deux registres distincts coexistent :

- **Voix produit (Gary dans Telegram, confirmations, erreurs)** : "tu", direct, jamais corporate. Comme un collègue compétent qui ne perd pas de temps.
- **Voix marketing (landing, site, communication externe)** : "vous", formel mais direct. Respect du visiteur B2B, sans corporate.

**Communs aux deux registres** :
- Phrases courtes. Pas de superlatifs.
- Métaphores : aucune. On dit ce qui se passe, pas ce que ça évoque.
- Pas de em dashes. Virgule, deux-points, point.
- Pas d'anglicismes.
- Pas d'emojis dans les confirmations Qonto (les écritures sont sérieuses). Emojis sobres (✓ ✗ ←) acceptés ailleurs.

**Exemples** :

| Contexte | ✗ Pas comme ça | ✓ Comme ça |
|---|---|---|
| Gary (produit) | "Devis créé avec succès ! 🎉" | "Devis 1500 € HT prêt. Je l'envoie à Jean ?" |
| Gary (produit) | "Oups, une erreur est survenue !" | "Qonto a refusé : TVA invalide. 0.085 ou 0.2 ?" |
| Marketing | "Découvrez Gary, votre allié business" | "Gérez vos factures à la voix." |
| Marketing | "Empower your freelance journey" | (pas d'anglicismes) |

## Strategic principles

1. **Sécurité d'abord** : la clé API Qonto **ne quitte jamais le client** (proxy Railway dédié). C'est notre principal différenciateur. Toute communication marketing doit le rappeler.
2. **Confirmation avant écriture** : aucune écriture Qonto sans validation explicite de l'utilisateur. Cohérent avec la copy et avec les composants UI (états "à confirmer / confirmé").
3. **Voice-first** : le mémo vocal est le canal d'entrée par défaut. Le texte est un fallback, pas l'inverse.
4. **Mémoire par client** : Gary se souvient (RAG par tenant) des conversations passées, préférences, projets. Privacy par design (isolation tenant).
5. **Multi-tenant SaaS** : 1 bot Telegram pour tous, 1 proxy Railway par client. L'architecture est invisible pour l'utilisateur final.

## Anti-references

Ce que Gary **n'est pas**, et que le design ne doit jamais évoquer :

- **Pas un chatbot SaaS classique** : pas de bulles bleues "ChatGPT-style", pas d'avatar de robot.
- **Pas une app fintech corporate** : pas de navy + gold, pas de iconographie banque (cadenas, billets, graphiques de marché).
- **Pas un outil de comptable austère** : pas d'Excel-like density, pas de tableaux gris.
- **Pas un produit "AI-first" hype** : pas de violet/rose néon, pas de "magic" copy, pas d'animations particles.
- **Pas un terminal/CLI tool** : malgré la dimension tech, on n'imite pas Vercel CLI ou Linear command palette en visuel.
- **Pas un outil pour devs** : la cible est non-tech, donc pas de blocs de code dans la landing, pas de jargon.

## Visual register cues

- **Vibe validée pour la v3** : Raycast / Cron / Arc — précis, lumineux, micro-détails travaillés, accent signature distinctif.
- **Theme** : light. Justifié par la scène cadrante : *freelance à 14h, lumière naturelle, MacBook au café.*
- **Color strategy** : Restrained par défaut, Committed sur les surfaces brand hero.
- **Couleur signature** : Gary Mint (`oklch(60% 0.16 165)`) — signal "validé" + marqueur de marque non-générique.

## Key surfaces (en priorité)

1. `landing/index.html` — first impression, conversion vers `t.me/[Bot]`.
2. `landing/setup-railway/index.html` — onboarding critique (le client doit déployer son proxy Railway, ce moment décide de la rétention).
3. `dashboard-ui/` — V2+, suivi devis/factures, conso tokens, exports.
4. Cards de confirmation Telegram (rendues comme des images depuis le bot, futur).

## Liens utiles

- Architecture technique : [ARCHITECTURE.md](ARCHITECTURE.md)
- Roadmap V1/V2 : `docs/superpowers/plans/`
- Disclaimer Qonto : [DISCLAIMER.md](DISCLAIMER.md) (Gary n'est pas affilié à Qonto)
