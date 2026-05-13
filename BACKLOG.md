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
- [B-002] (2026-05-13) Factures — ajouter une colonne pour afficher le titre/objet du devis dans le tableau
