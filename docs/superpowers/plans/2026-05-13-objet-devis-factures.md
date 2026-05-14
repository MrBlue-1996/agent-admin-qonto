# Colonne « Objet » dans le tableau Factures — plan d'implémentation

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Ajouter une colonne « Objet » au tableau Factures du dashboard, alimentée par le champ `header` du devis Qonto associé. Comportement : tronqué + tooltip natif, tiret si vide.

**Architecture:** On ajoute un champ texte nullable `header` sur `quote_snapshots`, peuplé à la synchro depuis le payload Qonto `/quotes`. La requête de listing factures (qui joint déjà `quote_snapshots`) l'expose dans `InvoiceRow.quote_header`. Le template ajoute une cellule entre N° devis et Client.

**Tech Stack:** FastAPI · SQLAlchemy 2.x async · Alembic · Jinja2 · Tailwind · HTMX

**Spec:** [docs/superpowers/specs/2026-05-13-objet-devis-factures-design.md](../specs/2026-05-13-objet-devis-factures-design.md)

---

### Task 1 : Champ `header` sur le modèle + migration Alembic

**Files:**
- Modify: `src/models/dashboard.py` (classe `QuoteSnapshot`, vers la ligne 107 après `quote_url`)
- Create: `alembic/versions/20260513_016_add_quote_header.py`

- [ ] **Step 1.1 : Ajouter le champ sur le modèle**

Dans `src/models/dashboard.py`, classe `QuoteSnapshot`, après la ligne `quote_url:` :

```python
    quote_url: Mapped[str | None] = mapped_column(String(500), nullable=True)
    header: Mapped[str | None] = mapped_column(Text, nullable=True)
```

Vérifier que `Text` figure dans la liste d'imports `from sqlalchemy import ...` en haut du fichier. S'il manque, l'ajouter à la liste existante (diff additif, ne pas réécrire les autres noms).

- [ ] **Step 1.2 : Créer la migration Alembic**

Créer `alembic/versions/20260513_016_add_quote_header.py` :

```python
"""Add header column to quote_snapshots.

Sert à afficher l'objet du devis (en-tête libre rempli sur Qonto) dans la
colonne « Objet » du tableau Factures du dashboard.

Revision ID: 016
Revises: 015
"""

import sqlalchemy as sa

from alembic import op

revision: str = "016"
down_revision: str | None = "015"
branch_labels: tuple[str, ...] | None = None
depends_on: tuple[str, ...] | None = None


def upgrade() -> None:
    op.add_column(
        "quote_snapshots",
        sa.Column("header", sa.Text(), nullable=True),
    )


def downgrade() -> None:
    op.drop_column("quote_snapshots", "header")
```

- [ ] **Step 1.3 : Vérifier que la migration s'applique sans erreur**

Run: `/Users/YarmaVideos/Developer/agent-qonto/.venv/bin/alembic upgrade head`
Expected: la sortie indique `Running upgrade 015 -> 016, Add header column to quote_snapshots`. Si Postgres n'est pas accessible en local, sauter (la migration sera vérifiée au déploiement VPS).

- [ ] **Step 1.4 : Commit**

```bash
git add src/models/dashboard.py alembic/versions/20260513_016_add_quote_header.py
git commit -m "feat(dashboard): champ header sur QuoteSnapshot + migration"
```

---

### Task 2 : Capter `header` à la synchro Qonto (TDD)

**Files:**
- Test: `tests/test_dashboard_sync.py` (vers la fin du fichier)
- Modify: `src/dashboard/sync.py` (fonction `_apply_quote_fields`, ligne 176)

- [ ] **Step 2.1 : Écrire le test qui échoue**

Ajouter en bas de `tests/test_dashboard_sync.py` :

```python
def test_apply_quote_fields_captures_header() -> None:
    """Le champ `header` du payload Qonto est posé sur le snapshot."""
    snapshot = QuoteSnapshot(tenant_id=uuid.uuid4(), qonto_id="q-1")
    raw = {
        "number": "D-2026-001",
        "issue_date": "2026-04-01",
        "total_amount": {"value": "1000.00", "currency": "EUR"},
        "status": "accepted",
        "header": "Vidéo institutionnelle Q2",
    }
    _apply_quote_fields(snapshot, raw, datetime.now(UTC))

    assert snapshot.header == "Vidéo institutionnelle Q2"


def test_apply_quote_fields_header_missing_stays_none() -> None:
    """Si Qonto ne renvoie pas `header`, le snapshot a `header = None`."""
    snapshot = QuoteSnapshot(tenant_id=uuid.uuid4(), qonto_id="q-2")
    raw = {
        "number": "D-2026-002",
        "issue_date": "2026-04-01",
        "total_amount": {"value": "1000.00", "currency": "EUR"},
        "status": "accepted",
    }
    _apply_quote_fields(snapshot, raw, datetime.now(UTC))

    assert snapshot.header is None
```

- [ ] **Step 2.2 : Lancer les tests, vérifier qu'ils échouent**

Run: `/Users/YarmaVideos/Developer/agent-qonto/.venv/bin/pytest tests/test_dashboard_sync.py::test_apply_quote_fields_captures_header tests/test_dashboard_sync.py::test_apply_quote_fields_header_missing_stays_none -v`
Expected: 2 ÉCHECS — `AttributeError: 'QuoteSnapshot' object has no attribute 'header'` (si Task 1 pas encore mergée dans la session) ou `AssertionError: assert None == 'Vidéo institutionnelle Q2'` (si Task 1 faite mais sync pas encore mise à jour).

- [ ] **Step 2.3 : Implémenter la capture dans `_apply_quote_fields`**

Dans `src/dashboard/sync.py`, fonction `_apply_quote_fields` ligne 176, après la ligne `snapshot.quote_url = raw.get("quote_url") or raw.get("pdf_url")` :

```python
    snapshot.quote_url = raw.get("quote_url") or raw.get("pdf_url")
    snapshot.header = raw.get("header")
    snapshot.synced_at = now
```

- [ ] **Step 2.4 : Lancer les tests, vérifier qu'ils passent**

Run: `/Users/YarmaVideos/Developer/agent-qonto/.venv/bin/pytest tests/test_dashboard_sync.py::test_apply_quote_fields_captures_header tests/test_dashboard_sync.py::test_apply_quote_fields_header_missing_stays_none -v`
Expected: 2 PASSED.

- [ ] **Step 2.5 : Commit**

```bash
git add tests/test_dashboard_sync.py src/dashboard/sync.py
git commit -m "feat(dashboard): sync capte le header des devis Qonto"
```

---

### Task 3 : Exposer `quote_header` dans `list_invoices` (TDD)

**Files:**
- Test: `tests/test_dashboard_invoices.py` (vers la fin du fichier, et helper `_quote` à mettre à jour)
- Modify: `src/dashboard/invoices.py` (dataclass `InvoiceRow` ligne 24, fonction `list_invoices` ligne 43)

- [ ] **Step 3.1 : Étendre le helper `_quote` pour accepter `header`**

Dans `tests/test_dashboard_invoices.py`, helper `_quote` (ligne 53) :

```python
def _quote(
    tenant_id: uuid.UUID,
    *,
    qonto_id: str,
    qonto_number: str = "D-001",
    quote_url: str | None = None,
    header: str | None = None,
) -> QuoteSnapshot:
    return QuoteSnapshot(
        tenant_id=tenant_id,
        qonto_id=qonto_id,
        qonto_number=qonto_number,
        client_qonto_id=None,
        issue_date=date(2026, 1, 1),
        amount_ht_cents=1_000,
        amount_ttc_cents=1_000,
        status="accepted",
        converted_invoice_qonto_id=None,
        quote_url=quote_url,
        header=header,
        synced_at=datetime.now(UTC),
    )
```

- [ ] **Step 3.2 : Écrire le test qui échoue**

Ajouter avant le dernier test du fichier (juste avant `test_list_clients_for_filter_only_clients_with_invoices`) :

```python
@pytest.mark.asyncio
async def test_list_invoices_includes_quote_header(db_session: AsyncSession) -> None:
    """`list_invoices` renvoie le header du devis joint dans `quote_header`."""
    tenant_id = await _seed_tenant(db_session)
    today = date(2026, 5, 8)

    db_session.add_all(
        [
            _quote(tenant_id, qonto_id="q-WITH", qonto_number="D-WITH", header="Vidéo TikTok"),
            _quote(tenant_id, qonto_id="q-NULL", qonto_number="D-NULL", header=None),
            _invoice(
                tenant_id,
                status="paid",
                issue=date(2026, 4, 1),
                qonto_number="F-WITH",
                qonto_quote_id="q-WITH",
            ),
            _invoice(
                tenant_id,
                status="paid",
                issue=date(2026, 4, 2),
                qonto_number="F-NULL",
                qonto_quote_id="q-NULL",
            ),
            _invoice(
                tenant_id,
                status="paid",
                issue=date(2026, 4, 3),
                qonto_number="F-NODEVIS",
                qonto_quote_id=None,
            ),
        ]
    )
    await db_session.commit()

    rows = await list_invoices(db_session, tenant_id, today=today)
    by_num = {r.invoice.qonto_number: r for r in rows}

    assert by_num["F-WITH"].quote_header == "Vidéo TikTok"
    assert by_num["F-NULL"].quote_header is None
    assert by_num["F-NODEVIS"].quote_header is None
```

- [ ] **Step 3.3 : Lancer le test, vérifier qu'il échoue**

Run: `/Users/YarmaVideos/Developer/agent-qonto/.venv/bin/pytest tests/test_dashboard_invoices.py::test_list_invoices_includes_quote_header -v`
Expected: ÉCHEC — `AttributeError: 'InvoiceRow' object has no attribute 'quote_header'`. (Si Postgres n'est pas accessible en local, le test échoue à la création de la table — c'est acceptable, on vérifiera sur VPS.)

- [ ] **Step 3.4 : Étendre `InvoiceRow` et la requête**

Dans `src/dashboard/invoices.py`, dataclass `InvoiceRow` ligne 24 :

```python
@dataclass
class InvoiceRow:
    """Une ligne du tableau factures, prête pour l'affichage."""

    invoice: InvoiceSnapshot
    client_name: str | None
    quote_number: str | None
    quote_url: str | None
    quote_header: str | None
    is_overdue: bool
```

Dans la même fonction `list_invoices`, le `select(...)` ligne 62 :

```python
    stmt = (
        select(
            InvoiceSnapshot,
            ClientSnapshot.name.label("client_name"),
            quote_alias.qonto_number.label("quote_number"),
            quote_alias.quote_url.label("quote_url"),
            quote_alias.header.label("quote_header"),
        )
```

Et la construction de `InvoiceRow` ligne 125 :

```python
    return [
        InvoiceRow(
            invoice=row.InvoiceSnapshot,
            client_name=row.client_name,
            quote_number=row.quote_number,
            quote_url=row.quote_url,
            quote_header=row.quote_header,
            is_overdue=is_overdue(row.InvoiceSnapshot.status, row.InvoiceSnapshot.due_date, today),
        )
        for row in rows
    ]
```

- [ ] **Step 3.5 : Lancer le test, vérifier qu'il passe**

Run: `/Users/YarmaVideos/Developer/agent-qonto/.venv/bin/pytest tests/test_dashboard_invoices.py::test_list_invoices_includes_quote_header -v`
Expected: PASSED (si Postgres accessible). Sinon noter qu'on vérifiera sur VPS et lancer au moins les tests de fonction pure :

Run: `/Users/YarmaVideos/Developer/agent-qonto/.venv/bin/pytest tests/test_dashboard_invoices.py -k is_overdue -v`
Expected: 4 PASSED — confirme qu'on n'a rien cassé côté code pur.

- [ ] **Step 3.6 : Commit**

```bash
git add tests/test_dashboard_invoices.py src/dashboard/invoices.py
git commit -m "feat(dashboard): list_invoices expose quote_header"
```

---

### Task 4 : Colonne « Objet » dans le template

**Files:**
- Modify: `src/dashboard/templates/dashboard.html` (thead + colspan de l'état vide)
- Modify: `src/dashboard/templates/_factures_rows.html` (corps des lignes + 2 sentinelles colspan)

**Trois colspan à mettre à jour de 6 → 7** : un dans `dashboard.html` (état vide), deux dans `_factures_rows.html` (sentinelle HTMX + ligne « Aucune facture ne correspond »).

- [ ] **Step 4.1 : Ajouter `<th>Objet</th>` dans le thead**

Dans `src/dashboard/templates/dashboard.html`, dans le `<thead>` du tableau factures (vers la ligne 162), insérer « Objet » entre « N° devis » et « Client » :

```html
        <thead>
          <tr>
            <th>Date</th>
            <th>N° facture</th>
            <th>N° devis</th>
            <th>Objet</th>
            <th>Client</th>
            <th class="text-right">Montant TTC</th>
            <th>Statut</th>
          </tr>
        </thead>
```

- [ ] **Step 4.2 : Mettre à jour le `colspan` de l'état vide dans `dashboard.html`**

Toujours dans `src/dashboard/templates/dashboard.html`, vers la ligne 179 (cas `{% else %}` quand `invoice_rows` est vide — message « L'import est en cours… » / « Aucune facture pour le moment. ») :

`<td colspan="6" ...>` → `<td colspan="7" ...>`

- [ ] **Step 4.3 : Ajouter la cellule « Objet » dans `_factures_rows.html`**

Dans `src/dashboard/templates/_factures_rows.html`, après la cellule du n° de devis (`</td>` de la cellule devis, vers la ligne 36), ajouter avant la cellule Client :

```jinja
      <td class="font-sans text-[14px] text-ink max-w-[220px]">
        {% if row.quote_header %}
          <span title="{{ row.quote_header }}" class="block truncate">{{ row.quote_header }}</span>
        {% else %}
          <span class="text-ink-3">—</span>
        {% endif %}
      </td>
      <td class="font-sans text-[14px] text-ink">{{ row.client_name or "—" }}</td>
```

- [ ] **Step 4.4 : Mettre à jour les deux `colspan="6"` → `colspan="7"` dans `_factures_rows.html`**

Deux occurrences à modifier (lignes ~59 et ~66) :
- Sentinelle HTMX « Chargement… »
- État vide « Aucune facture ne correspond à ces filtres. »

- [ ] **Step 4.5 : Test visuel local (si possible)**

Lancer le dashboard en local si possible et vérifier :
- La colonne « Objet » apparaît à la bonne position.
- Un devis sans `header` (état actuel après migration) affiche `—`.
- Le tableau reste lisible (pas de débordement, pas de scroll horizontal sur écran 1280px+).

Sinon, la vérif visuelle se fait sur le VPS après déploiement (Task 5).

- [ ] **Step 4.6 : Commit**

```bash
git add src/dashboard/templates/dashboard.html src/dashboard/templates/_factures_rows.html
git commit -m "feat(dashboard): colonne Objet (en-tête du devis) dans le tableau factures"
```

---

### Task 5 : Déploiement + resync

**Préconditions :** Tasks 1-4 mergées sur `main` via PR.

- [ ] **Step 5.1 : Créer la PR et la merger**

```bash
gh pr create --base main --head $(git branch --show-current) \
  --title 'feat(dashboard): colonne Objet (en-tête du devis) dans le tableau factures (B-002)' \
  --body 'Spec: docs/superpowers/specs/2026-05-13-objet-devis-factures-design.md'
gh pr merge --squash
```

- [ ] **Step 5.2 : Déployer sur le VPS**

```bash
ssh root@187.77.219.70 "cd /opt/agent-qonto && git fetch && git checkout main && git pull && docker compose build app && docker compose up -d app"
```

La migration Alembic 016 se joue automatiquement au démarrage du conteneur.

- [ ] **Step 5.3 : Vérifier que le VPS est à jour**

```bash
ssh root@187.77.219.70 "cd /opt/agent-qonto && git rev-parse HEAD"
```

Comparer avec `git rev-parse origin/main` localement → doivent être égaux.

- [ ] **Step 5.4 : Choisir le moment où les `header` se peupleront**

Après la migration, les `header` des `QuoteSnapshot` existants sont `NULL` jusqu'à la prochaine resync (la fonction `sync_quotes` fait DELETE + INSERT, donc une seule passe suffit pour tout repeupler). Deux options :

- **Attendre le cron quotidien** (~13h max) — recommandé, zéro intervention manuelle, l'utilisateur voit la colonne se remplir progressivement.
- **Forcer côté utilisateur** : déclencher une resync depuis l'agent Telegram ou recharger le dashboard d'un compte spécifique (le code de resync est exposé via les commandes utilisateur).

Choix par défaut : attendre le cron quotidien. Le mentionner dans la description de la PR.

- [ ] **Step 5.5 : Vérification end-to-end**

Ouvrir `https://bot.yannick.tech/dashboard/` (avec un compte tenant qui a des factures liées à des devis) :
- La colonne **Objet** apparaît entre N° devis et Client.
- Pour les devis dont le `header` est rempli sur Qonto, l'objet s'affiche après resync.
- Pour les autres, **—** s'affiche.
- Le texte long est tronqué avec un `…` et le tooltip natif fonctionne au survol.

---

## Verification finale

Après déploiement :
- [ ] Tous les tests Python passent : `pytest -q` (en environnement avec Postgres, idéalement CI)
- [ ] La page dashboard charge sans erreur 500 (vérif `docker compose logs app --tail=50` sur VPS)
- [ ] Au moins une ligne du tableau affiche un objet non vide (après resync)
- [ ] L'attribut `title` est bien présent sur les textes tronqués (inspecter l'élément dans le navigateur)
