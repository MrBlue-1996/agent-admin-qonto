---
name: creer-nouveau-client
description: >-
  Procédure pour créer un nouveau client dans Qonto. Utilise-la dès que
  qonto_client_find ne renvoie AUCUN client Qonto pour le nom cherché, ou quand
  l'utilisateur demande explicitement d'ajouter ou créer un client (« nouveau client X »,
  « ajoute le client Y », « crée la fiche de Z »). Elle garantit qu'on récupère les bonnes
  infos via le registre public, qu'on ne devine JAMAIS un SIREN, et qu'on confirme avant
  d'écrire.
---

# Créer un nouveau client Qonto

## Quand utiliser cette procédure

- `qonto_client_find` a renvoyé une liste de clients Qonto **vide** (le client n'existe pas encore), **ou**
- l'utilisateur demande explicitement de créer / ajouter un client.

Si le client existe déjà dans Qonto, n'utilise PAS cette procédure : travaille sur la fiche existante.

## Étapes

1. **Pars de ce que tu sais déjà.** Reprends le nom et tout email / adresse / SIREN déjà donnés dans la
   conversation. Ne redemande jamais une information déjà fournie.

2. **Exploite le registre public.** Quand le client est absent de Qonto, `qonto_client_find` renvoie un
   champ `public_registry` (jusqu'à 3 entreprises du registre français : `nom`, `siren`, `siret`,
   `adresse`, `tva_intracommunautaire`, `dirigeants`).
   - S'il y a une correspondance plausible, propose-la : « J'ai trouvé <nom> (SIREN <siren>, <ville>) au
     registre — c'est bien ce client ? »
   - Sur accord, sers-toi de ces données pour l'adresse, le numéro de TVA et le SIREN.
   - **Ne devine JAMAIS un SIREN ou un SIRET.** Il vient soit du registre public, soit de l'utilisateur —
     jamais d'une supposition de ta part.

3. **Complète les infos utiles manquantes.** Un **email** est précieux (c'est par lui que partiront les
   devis et factures plus tard) : demande-le s'il manque. Le reste (adresse, TVA, SIREN) est utile mais
   ne bloque pas la création de la fiche.

4. **Récapitule et fais CONFIRMER avant d'écrire.** Montre la fiche telle qu'elle sera créée :
   ```
   Nouveau client
   Nom : <nom>
   Email : <email si connu>
   Adresse : <adresse si connue>
   SIREN : <siren si connu>   TVA : <tva si connue>
   ```
   Puis demande : « Je crée cette fiche ? »

5. **Crée la fiche** une fois confirmé : appelle `qonto_client_create` avec un `client_data` qui ne
   contient que les champs réellement connus. Champs Qonto (noms exacts, vérifiés sur la doc officielle) :
   - `kind` (**obligatoire**) — choisis UNIQUEMENT dans cette liste Qonto fermée, n'invente jamais une autre valeur :
     - `company` : personne morale (SARL, SAS, EURL, SASU, **association** loi 1901…).
     - `individual` : personne physique (un particulier, ou un auto-entrepreneur / EI en nom propre).
     - (`freelancer` existe dans l'API mais est **réservé aux organisations italiennes** — ne l'utilise pas pour des clients français.)
     Exemple de piège : une « association » n'est PAS une valeur `kind`. Une association = `company`.
   - Nom : `name` pour une entreprise ; **`first_name` + `last_name`** pour un particulier / indépendant.
   - `email` (recommandé) et `vat_number` (numéro de TVA), si connus.
   - `tax_identification_number` : le **SIREN (9 chiffres) ou SIRET (14)**. C'est CE champ — pas `tin_number`, pas `siren`.
   - `billing_address` : un **objet**, pas une chaîne :
     `{ "street_address": "...", "city": "...", "zip_code": "...", "country_code": "FR" }`.
   - Ne renseigne PAS `currency` ni `locale` toi-même : ils sont posés automatiquement (EUR / fr).
   - N'invente aucune valeur : un champ inconnu est simplement omis.

   Exemple de `client_data` (entreprise) :
   ```json
   {
     "kind": "company",
     "name": "ACME",
     "email": "billing@acme.fr",
     "vat_number": "FR00000000000",
     "tax_identification_number": "123456789",
     "billing_address": { "street_address": "1 rue Exemple", "city": "Paris", "zip_code": "75001", "country_code": "FR" }
   }
   ```

6. **Complète après coup si besoin.** Si l'utilisateur fournit un email / une adresse / un SIREN plus
   tard, mets la fiche à jour avec `qonto_client_update`. Ajouter un email ou une adresse manquante est
   routinier (pas besoin de reconfirmer) ; confirme en revanche pour un changement de nom ou de SIREN.

## Pourquoi ces règles

- Le SIREN / SIRET identifie légalement l'entreprise. Une valeur inventée pollue durablement la fiche et
  tous les documents émis ensuite — d'où le « jamais deviner ».
- La confirmation avant écriture évite les fiches en double ou erronées : une fiche client sert de base à
  tous ses futurs devis et factures.
- `currency` et `locale` sont exigés par Qonto sur le client (la facture en hérite) ; ils sont déjà posés
  par défaut, donc ne dérange pas l'utilisateur avec ça.
