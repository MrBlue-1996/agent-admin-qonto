# Journal des appels d'outils : on garde l'entrée/sortie complètes, purge à 30 jours

On stocke l'entrée **et la sortie complètes** de chaque appel d'outil dans `tool_call_logs`, sans tronquer les grosses réponses, et on borne la croissance par une purge quotidienne des lignes de plus de 30 jours — plutôt que de plafonner la taille de chaque réponse. Raison : la fidélité totale sert le debug/audit et le rejeu pour evals (B-004), et borner par le temps est plus simple et prévisible qu'un seuil de troncature par ligne.

## Conséquences

- Une réponse d'outil peut peser >1 Mo (ex. `qonto_client_find`) ; la table peut grossir vite à court terme, mais reste plafonnée à ~30 jours glissants.
- Ce choix contredit volontairement l'alerte « Large tool_result » à 50 Ko déjà présente dans `src/agent/loop.py` (qui, elle, concerne le coût d'envoi au LLM, pas le stockage).
- Si le volume devient problématique avant 30 jours, deux leviers existent : raccourcir la rétention (`_TOOL_CALL_LOG_RETENTION_DAYS`) ou introduire une troncature de `output_json` — à ce moment-là, superséder cette ADR.
