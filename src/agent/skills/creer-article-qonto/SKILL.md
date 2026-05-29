---
name: creer-article-qonto
description: >-
  Procédure pour créer un article (prestation ou bien) dans la bibliothèque Qonto.
  Utilise-la dès que qonto_product_find ne renvoie AUCUN article correspondant et qu'il faut
  l'ajouter — pendant la création d'un devis ou d'une facture, ou sur demande explicite
  (« ajoute l'article X », « crée la prestation Y à tel prix »). Elle garantit qu'on ne crée
  pas de doublon, qu'on applique le bon taux de TVA sans le deviner, et qu'on confirme avant d'écrire.
---

# Créer un article dans la bibliothèque Qonto

## Quand utiliser cette procédure

- `qonto_product_find` ne renvoie **aucun** article correspondant et il faut en ajouter un
  (typiquement pendant un devis / une facture), **ou**
- l'utilisateur demande explicitement d'ajouter un article à sa bibliothèque.

Si l'article existe déjà dans Qonto, ne le recrée pas : réutilise-le.

## Étapes (à répéter pour chaque article)

1. **Cherche d'abord** avec `qonto_product_find`. Compare au nom voulu : si un article correspond
   (même avec des accents / une casse / un pluriel légèrement différents), **réutilise-le** — pas de
   doublon. `qonto_product_create` revérifie de lui-même l'existence avant de créer, mais cette
   recherche te sert à proposer le bon article à l'utilisateur.

2. **Nom** (`title`). Reprends le libellé donné, **première lettre en majuscule** (« Tournage »,
   « Étalonnage »). L'article accepte jusqu'à **120 caractères**, mais garde un titre court (idéalement
   ≤ 40) : il s'affiche ensuite sur les devis/factures, où chaque ligne est limitée à 40 caractères.

3. **Description** (`description`, ≤ 600 caractères). Remplis-la **uniquement si l'utilisateur l'a
   précisée**. Sans précision, laisse ce champ vide — n'invente pas de description.

4. **Unité** (`unit`). Côté Qonto, le champ est **libre** ; mais privilégie ces valeurs standard
   (reconnues par Qonto pour la facturation électronique française), choisies selon la nature :
   - prestation au temps : `day` (jour), `hour` (heure), `week`, `month`, `year` ;
   - au forfait / à la pièce : `unit` ;
   - bien au poids ou à la mesure : `kilogram`, `gram`, `meter`, `square_meter`, `liter` ;
   - lot d'articles : `number_of_articles`.
   Si aucune ne convient, **laisse l'unité vide** plutôt que d'inventer un libellé non standard.

5. **Prix unitaire HT** (`unit_price_value`, **obligatoire**). Prends le tarif donné par l'utilisateur,
   en chiffres et sans symbole € (ex : « 650.00 »). **S'il n'a pas donné de prix, demande-le** : on ne
   devine jamais un tarif.

6. **TVA** (`vat_rate`). Si l'utilisateur **n'a pas précisé** de taux : **ne demande rien et ne devine
   rien** — laisse `vat_rate` vide. L'outil applique automatiquement ton **taux habituel** (déduit de
   tes articles Qonto puis mémorisé, exactement comme l'IBAN des factures). Si l'utilisateur **a
   précisé** un taux, passe-le au format décimal (20 % → « 0.20 », 8,5 % → « 0.085 »).
   - Pour le récapitulatif : si tu connais déjà le taux habituel (il figure dans le profil), affiche-le ;
     sinon dis simplement « ton taux de TVA habituel ».
   - Si l'outil répond `needs_vat` (aucun taux connu, rien à déduire), demande **une seule fois** le
     taux à l'utilisateur, puis relance la création avec ce taux.

7. **Type** (`product_type`). `service` pour une prestation (tournage, montage, conseil…), `good` pour
   un bien matériel. Dans le doute pour une prestation, c'est `service`.

8. **Quantité** : ce **n'est pas** une propriété de l'article. La quantité (1 par défaut) se fixe quand
   l'article devient une **ligne de devis/facture**, pas ici. Ne la passe pas à `qonto_product_create`.

9. **Récapitule et fais CONFIRMER avant de créer.** Montre l'article tel qu'il sera créé :
   ```
   Nouvel article
   Nom : <title>
   Prix HT : <prix> €   TVA : <taux ou « habituel »>
   Unité : <unit si choisie>
   Type : <service/good>
   ```
   Puis demande : « Je crée cet article ? » Sur accord, appelle `qonto_product_create` avec les seuls
   champs connus. **Répète** l'opération pour chaque article suivant.

## Pourquoi ces règles

- **Pas de doublon** : la bibliothèque est un catalogue réutilisable ; deux articles quasi identiques
  la polluent et faussent les futurs devis. D'où la recherche préalable.
- **TVA jamais devinée** : un mauvais taux se propage à tous les documents émis. On part donc du taux
  réellement utilisé par l'entreprise (déduit de Qonto) et on ne demande qu'en tout dernier recours.
- **Prix jamais deviné** : le tarif engage commercialement — il vient de l'utilisateur, point.
- **Confirmation avant écriture** : un article créé sert de base à tous ses usages futurs ; mieux vaut
  valider une fois de trop.
