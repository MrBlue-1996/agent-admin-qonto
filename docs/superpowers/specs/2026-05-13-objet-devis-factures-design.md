# Colonne « Objet » dans le tableau Factures du dashboard

**Date :** 2026-05-13
**Origine :** B-002 (backlog)
**Auteur :** Claude + Yannick

## Contexte

Sur la page Factures du dashboard, chaque ligne affiche `N° facture · N° devis · Client · Montant · Statut`. Les numéros de devis (ex. `D-2026-004`) ne disent rien sur la nature du travail. L'utilisateur doit cliquer pour voir l'objet du devis, ce qui casse la lecture rapide du tableau.

On ajoute une colonne **« Objet »** qui reprend l'**en-tête** (`header`) du devis Qonto associé.

## Objectif utilisateur

Identifier d'un coup d'œil ce qu'une facture facture, sans cliquer sur la pièce.

## UI

Nouvelle colonne insérée entre **N° devis** et **Client** :

| Date | N° facture | N° devis | **Objet** | Client | Montant TTC | Statut |

Comportement :
- **En-tête vide ou pas de devis lié** → tiret `—` discret (cohérent avec les autres colonnes).
- **Texte long** → troncature CSS à ~220px (`truncate` Tailwind, `text-overflow: ellipsis`), tooltip natif via l'attribut `title` au survol.
- Pas de tri sur cette colonne (le tri par date reste).

## Données

`QuoteSnapshot` ne stocke pas le `header` aujourd'hui. On l'ajoute.

**Modèle :**
- Nouveau champ `header: Mapped[str | None]` sur `QuoteSnapshot` ([src/models/dashboard.py:85](../../../src/models/dashboard.py)).
- Type `Text` (longueur libre, l'en-tête Qonto n'a pas de limite stricte).

**Migration Alembic :**
- Fichier dans `alembic/versions/` qui fait `ADD COLUMN header TEXT NULL` sur `quote_snapshots`.
- Rétro-compatible : les lignes existantes prennent `NULL`.

**Synchro :**
- Dans `_apply_quote_fields` ([src/dashboard/sync.py:176](../../../src/dashboard/sync.py)), ajouter `snapshot.header = raw.get("header")`.
- `sync_quotes` fait déjà DELETE + INSERT à chaque resync : les `header` se remplissent automatiquement au prochain passage.
- `sync_one_quote` passe par `_apply_quote_fields` également : OK pour les MAJ unitaires.

**État transitoire après déploiement :** les `QuoteSnapshot` existants auront `header = NULL` tant que la resync complète n'a pas tourné. La colonne **Objet** affichera donc `—` partout entre le déploiement et la première resync (cron quotidien, ~13h max). C'est la raison du point 3 du plan de déploiement (déclencher la resync manuellement).

## Code à modifier

| Fichier | Changement |
|---|---|
| `src/models/dashboard.py` | Champ `header` sur `QuoteSnapshot` |
| `alembic/versions/<new>.py` | Migration `ADD COLUMN header` |
| `src/dashboard/sync.py` | `_apply_quote_fields` capte `raw["header"]` |
| `src/dashboard/invoices.py` | `InvoiceRow.quote_header`, query inclut `quote_alias.header` |
| `src/dashboard/templates/dashboard.html` | Nouveau `<th>Objet</th>` + `colspan` 6→7 sur l'état vide (cas `{% else %}` quand `invoice_rows` est falsy) |
| `src/dashboard/templates/_factures_rows.html` | Nouvelle `<td>` avec troncature/tooltip + **deux** `colspan` 6→7 (sentinelle HTMX et ligne « Aucune facture ne correspond ») |

## Tests

Sous `tests/test_dashboard_invoices.py` et `tests/test_dashboard_sync.py` :
- `list_invoices` renvoie `quote_header` quand le devis a un en-tête.
- `list_invoices` renvoie `quote_header = None` quand le devis n'en a pas ou qu'aucun devis n'est lié.
- `_apply_quote_fields` lit `raw["header"]` et le pose sur le snapshot.

## Hors scope V1

- La recherche du tableau ne fouille pas l'en-tête (juste n° facture, n° devis, nom client comme aujourd'hui).
- Pas de tri sur la nouvelle colonne.
- Pas de page dédiée « Devis » (le tableau Devis Qonto reste inchangé).

## Déploiement

1. Merge sur `main`.
2. `git pull` + `docker compose up -d app` sur le VPS (la migration Alembic se joue au démarrage du conteneur).
3. Déclencher une resync complète manuellement pour peupler `header` sur les devis existants (sinon attendre le cron quotidien ~13h).

## Vérification

- Ouvrir le dashboard, vérifier que la colonne **Objet** apparaît.
- Vérifier qu'une facture avec un devis dont le `header` est rempli affiche bien le texte.
- Vérifier qu'une facture sans devis ou avec un en-tête vide affiche **—**.
- Survoler un texte tronqué et confirmer le tooltip natif.
