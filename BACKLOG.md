# Backlog — pense-bête

> Boîte à idées tampon. Une idée arrive ici en quelques secondes.
> Quand on l'intègre à un PRD, on utilise `scripts/move_from_backlog.py`.

## Comment ça marche

1. **Ajouter** une idée → nouvelle ligne au format :
   `- [B-XXX] (YYYY-MM-DD) idée en une phrase`
   Le `XXX` est le plus grand ID existant + 1, sur 3 chiffres.

2. **Déplacer** une idée vers un PRD :
   ```
   python scripts/move_from_backlog.py B-042 docs/superpowers/specs/foo.md
   ```
   Le script ajoute un TODO en bas du PRD et supprime la ligne d'ici, dans le même run.

3. **Intégrer proprement** dans le PRD : éditer le PRD pour fondre le TODO dans la bonne section, puis supprimer la ligne TODO. Cette étape reste manuelle (le script ne devine pas où l'idée s'insère sémantiquement).

## Idées en attente

<!-- Format : `- [B-XXX] (YYYY-MM-DD) idée` -->
- [B-001] (2026-05-08) Dashboard — calcul prédictif Random Forest du CA annuel ou mensuel à n+1 / m+1, par client ou global
- [B-002] (2026-05-17) Harness — vérifier strictement le retour Qonto (status 2xx + body cohérent) avant d'annoncer "envoyé" à l'utilisateur, pour éviter les fake-success (réf. talk Tejas Kumar / IBM "Harnesses in AI")
- [B-003] (2026-05-17) Harness — réécrire les descriptions des tools LLM (qonto_create_invoice, qonto_finalize_invoice, etc.) en "quand utiliser / pré-conditions / arguments / effet exact" plutôt que descriptions génériques
- [B-004] (2026-05-17) Harness — table `tool_call_log` qui capture l'input et l'output complets de chaque appel d'outil (pas seulement les conversations), pour 3 usages : (1) debug et audit forensique, (2) **analytics d'usage** — compter les hits par outil sur une fenêtre glissante (7/30 jours) pour identifier les outils morts à retirer du system prompt, (3) base pour evals (rejouer un tool_call avec input réel). MVP suffisant : `logger.info("tool_call tenant=%s tool=%s status=%s ms=%d", ...)` dans `src/agent/loop.py` ligne ~770, persistance dans la table dans un 2ème temps
- [B-005] (2026-05-17) Harness — context window adaptatif par vector search sur l'historique conversation, plutôt que ramener tout l'historique brut à chaque tour
- [B-006] (2026-05-17) Harness — serveur MCP qui expose les capacités Gary (créer devis, lister factures, suivre paiements) appelable depuis Claude / ChatGPT / Cursor, pas seulement Telegram
- [B-007] (2026-05-17) Harness — stratégie retry/fallback intelligent sur erreur Qonto (TVA invalide, client introuvable, etc.) : suggérer une correction au LLM au lieu de renvoyer l'erreur brute à l'utilisateur
- [B-008] (2026-05-17) Harness — suite d'evals automatisée sur scénarios connus (créer devis, modifier devis, finaliser, envoyer) à passer avant chaque release du serveur central
- [B-009] (2026-05-18) Skill `creer-devis-qonto` — procédure multi-étapes que Gary suit pour créer un devis (résolution client via qonto_client_find, recherche d'articles existants, dictée des lignes, validation TVA, confirmation avant écriture, send_quote optionnel). Sort la procédure du system prompt et du "BEFORE calling" de `qonto_create_quote`
- [B-010] (2026-05-18) Skill `creer-nouveau-client` — procédure quand qonto_client_find ne trouve rien : extraction infos (nom, email, SIRET/TVA, adresse), enrichissement via base publique si demandé, confirmation, qonto_client_create. Sort la logique de fallback du tool find
