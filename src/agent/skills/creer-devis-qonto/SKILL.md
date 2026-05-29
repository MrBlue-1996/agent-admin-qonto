---
name: creer-devis-qonto
description: >-
  Procédure complète pour créer un devis dans Qonto, du client au lien d'aperçu. Utilise-la dès que
  l'utilisateur veut établir / faire / préparer un devis (« fais un devis pour X », « prépare un devis »,
  « devis pour le projet Y »). Elle orchestre la recherche/création du client et des articles, applique
  les bons formats, montre un récapitulatif clair, et ne crée RIEN sans confirmation. Elle renvoie vers
  les procédures creer-nouveau-client et creer-article-qonto au bon moment.
---

# Créer un devis Qonto

## Quand utiliser cette procédure

Dès que l'utilisateur veut **faire / établir / préparer un devis**. C'est la procédure chef d'orchestre :
elle s'appuie sur `qonto_create_quote` et renvoie vers les procédures **creer-nouveau-client** et
**creer-article-qonto** quand il faut résoudre un client ou un article absent.

## Le devis en bref (formats réels)

`qonto_create_quote` attend un objet `quote_data` :
- `client_id` (**obligatoire**) — voir étape 1 ;
- `issue_date` et `expiry_date` (**obligatoires**, format `AAAA-MM-JJ`) — voir étape 5 ;
- `currency` : « EUR » ;
- `items` : la liste des lignes (voir étape 3) ;
- `header` (optionnel) : le titre du projet (étape 2) ;
- `discount` (optionnel) : remise globale `{ "type": "percentage" | "amount", "value": "10" }`.
- **Ne mets jamais de `number`** (Qonto le génère). Un devis **n'a pas d'IBAN** — ne le cherche pas.

Une ligne de `items` :
`{ "title": "...", "quantity": "2", "unit_price": { "value": "300.00", "currency": "EUR" },
"vat_rate": "0.20", "description"?: "...", "discount"?: { "type": "percentage", "value": "10" } }`
Montants en **chaîne**, TVA en **fraction** (« 0.20 » = 20 %), quantité en **chaîne**.

## Étapes

1. **Client.** Résous-le avec `qonto_client_find`.
   - Trouvé → garde son `client_id`.
   - Absent → applique la procédure **creer-nouveau-client** (registre, confirmation, création), puis
     reviens avec le `client_id`.

2. **Titre du projet.** Reprends / demande un intitulé court (ex. « Film institutionnel — Mairie de X »)
   et mets-le dans `header`. S'il n'y en a pas, laisse vide.

3. **Articles (+ remise + description).** Pour chaque prestation ou bien :
   - cherche l'article avec `qonto_product_find` ;
     - trouvé → reprends son **prix** et sa **TVA** depuis la bibliothèque (ne les redemande pas) ;
     - absent → applique la procédure **creer-article-qonto** (propose, confirme, prix demandé, taux
       habituel), puis utilise l'article créé ;
   - **quantité** : demande-la (défaut **1**) ;
   - **remise** si nécessaire : sur la ligne (`discount` de l'item) ou globale (`discount` du devis),
     au format `{ type: "percentage" | "amount", value }` ;
   - **description** : rédige toi-même une description courte et claire de la prestation/du bien pour la
     ligne (champ `description`). Reprends celle de la bibliothèque si elle existe, sinon écris-la — reste
     factuel, ne va pas inventer de détails techniques non fournis ;
   - ajoute la ligne à `items`. **Répète** pour chaque article.

4. **Dates.** `issue_date` = aujourd'hui ; `expiry_date` = +30 jours par défaut (ou la date demandée).
   Format `AAAA-MM-JJ`.

5. **Récapitulatif — montre-le AVANT de créer**, en **lignes simples** (PAS de bloc de code, PAS de
   tableau, sinon le gras ne s'affiche pas), exactement dans ce format :

   Client : <nom>

   <Article 1> ; <PU>€ x <qté> = <total ligne>€
   <Article 2> ; <PU>€ x <qté> = <total ligne>€
   -------
   Remise : <x % ou montant, sinon 0%>
   Total HT : <montant>€
   TVA <taux>%
   **TOTAL TTC : <montant>€**

   - La ligne de séparation `-------` se place entre le dernier article et la remise.
   - La dernière ligne **TOTAL TTC** est en **gras** (écris-la entre `**…**`).
   - Si toutes les lignes ont le **même** taux de TVA → « TVA X% ». Si les taux **diffèrent**, affiche le
     **montant** de TVA (« TVA : 230€ ») plutôt qu'un seul pourcentage qui serait faux.
   - Le titre de projet et les descriptions d'articles n'apparaissent pas dans le récap (ils restent sur le devis).

6. **Confirmation.** Attends un « ok » explicite. **Ne crée rien avant.** Sur accord → `qonto_create_quote`.

7. **Lien d'aperçu.** N'écris pas d'URL toi-même : après création, un bouton **« Voir le devis N°… »**
   est ajouté automatiquement à partir de la réponse Qonto. Annonce simplement que le devis est créé,
   avec son numéro.

8. **Retours.** Attends les retours de l'utilisateur, puis agis sur le devis **existant** (ne le recrée
   pas — si l'utilisateur confirme juste après coup, il veut envoyer/modifier, pas un doublon) :
   - corriger une ligne / un montant → `qonto_update_quote` (tant que le devis est en brouillon) ;
   - l'envoyer au client → `qonto_send_quote` ;
   - le transformer en facture → `qonto_validate_quote`.
   Chacune de ces actions demande sa propre confirmation.

## Pourquoi ces règles

- **Client et articles résolus d'abord** : un devis pointe vers un vrai client et de vrais articles ;
  chercher avant de créer évite les doublons.
- **Rien sans confirmation** : un devis est un document commercial ; on le montre puis on attend le feu vert.
- **Pas d'IBAN, pas de `number`** : Qonto ne les attend pas sur un devis (numéro auto-généré, IBAN propre
  à la facture) — les inventer casse la création.
- **Lien en bouton automatique** : la réponse Qonto porte le lien, le système en fait un bouton ; coller
  une URL à la main est inutile et risqué.
