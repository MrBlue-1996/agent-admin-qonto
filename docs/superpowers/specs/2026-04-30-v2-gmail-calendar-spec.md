# Agent Qonto V2 — Gmail & Google Calendar via Composio

> Spec issue de la session de brainstorming du 30/04/2026.
> Statut : **decision record** — pas d'implementation prevue a court terme.

---

## Objectif

Ajouter Gmail et Google Calendar a l'agent Telegram pour les freelances Premium. L'agent peut envoyer des devis/factures par email, lire les emails entrants pour enrichir le contexte business, creer des evenements Calendar, et etre proactif avec un recap matinal.

## Decisions validees

### 1. Composio comme couche d'integration

**Decision :** Utiliser [Composio](https://composio.dev/) pour gerer l'OAuth et les tool calls Gmail/Calendar.

**Raison :** Composio gere l'auth OAuth Google, les tokens, les refresh tokens. Evite de recoder l'OAuth pour chaque service. 1000+ integrations disponibles pour le futur.

**Ce que Composio ne remplace PAS :** Le proxy Railway Qonto. La cle API Qonto reste chez le client — c'est un avantage concurrentiel et un argument de confiance. Composio gere uniquement les services tiers (Gmail, Calendar, et futurs).

### 2. Business model

**Decision :** 2 paliers.

| Palier | Prix | Inclus |
|--------|------|--------|
| Essentiel | 9.90 EUR/mois | Qonto (50 ecritures), RAG, vocal |
| Premium | 14.90 EUR/mois | Qonto illimite + Gmail + Calendar + agent proactif |

**Analyse de cout Premium :**

| Poste | Cout/client/mois |
|-------|-----------------|
| Base existante (Railway, LLM, Whisper, VPS) | ~5-7 EUR |
| Composio (~175 calls/client) | ~0 EUR (free tier 20K = 114 clients) |
| Composio (plan 29$/mois pour 200K calls) | ~0.05 EUR/client a 200 clients |
| LLM supplementaire (scan emails, proactivite) | ~1-2 EUR |
| **Total** | **~7-9 EUR** |
| **Marge sur 14.90 EUR** | **~6-8 EUR** |

### 3. Connexion OAuth Google

**Decision :** A la demande (Option C).

- Pas de gate global, pas de nouvel etat dans onboarding_step
- Quand le freelance fait une action Gmail/Calendar sans avoir connecte Google, l'agent repond : "Tu n'as pas encore connecte Gmail. Tape /gmail pour le faire."
- Le lien OAuth est genere par Composio
- Check `has_gmail_connected` au moment de l'action, pas dans le flow d'onboarding

### 4. Cas d'usage Gmail

**Envoi de devis/factures par email :**
- Le freelance dit "envoie le devis DEV-042 a ACME par email"
- L'agent genere un corps de mail personnalise (pas le template Qonto generique)
- Confirmation avant envoi (meme pattern que les ecritures Qonto)
- Tool call Composio : Gmail send avec piece jointe PDF

**Lecture emails entrants :**
- **Frequence :** polling toutes les heures
- **Filtrage V2 :** uniquement les emails des expediteurs connus dans la base clients Qonto (zero cout LLM, zero faux positifs)
- **Filtrage V3 :** ajout d'un scan LLM (Haiku) pour detecter les nouveaux clients potentiels
- **Indexation :** les emails pertinents sont indexes dans le RAG business du client
- Le freelance sait exactement quels emails l'agent lit (= ses clients Qonto)

### 5. Cas d'usage Google Calendar

- Creer, modifier, supprimer des RDV a la demande ("RDV jeudi 14h avec ACME")
- Creation automatique quand c'est clair dans un memo vocal ou email
- Confirmation avant creation (sauf si l'info est sans ambiguite)

### 6. Agent proactif

**Notifications urgentes (immediat) :**
- Demande de devis/facture par email
- Mention d'un montant ou echeance proche
- Facture impayee avec echeance depassee

**Recap matinal (tous les jours a 6h) :**
- L'agent croise 3 sources : emails entrants, etat Qonto, RAG
- Format liste simple, pas de suggestions d'actions :
```
Bonjour ! Voici ton recap :
- ACME attend un devis montage (email du 28/04)
- Devis DEV-042 pour KSA : pas de reponse depuis 5j
- Facture FAC-018 KADO : impayee, echeance hier
```
- Envoye uniquement si des actions sont en attente (pas de message vide)

---

## Architecture technique (esquisse)

```
Agent Qonto (backend central)
+-- Composio SDK
|   +-- Gmail (OAuth managed)
|   |   +-- send_email (envoi devis/factures)
|   |   +-- read_inbox (polling horaire)
|   +-- Google Calendar (OAuth managed)
|       +-- create_event / update_event / delete_event
+-- Nouveau cron job : email_scan_loop (toutes les heures)
+-- Nouveau cron job : morning_recap (6h)
+-- Nouveau modele : GoogleConnection (tenant_id, composio_entity_id, connected_at)
+-- Nouveaux tools agent : gmail_send, gmail_read, calendar_create, calendar_update, calendar_delete
```

**Ce qui ne change PAS :**
- Le proxy Railway Qonto (inchange)
- Le WebSocket cloud <-> proxy (inchange)
- L'onboarding_step state machine (inchange)
- Le RAG existant (enrichi avec les emails, meme pipeline)

---

## Hors scope V2

- WhatsApp Business API (V3)
- Dashboard web (V3)
- Scan LLM des emails hors clients connus (V3)
- Whisper self-hosted (quand > 200 clients)
- Export donnees

---

## Risques identifies

| Risque | Mitigation |
|--------|-----------|
| Composio change son pricing | Free tier couvre longtemps. Fallback : impl OAuth direct |
| Cout LLM proactivite explose | Filtrage par expediteur connu = quasi zero LLM en V2 |
| Privacy emails | Seuls les emails des clients Qonto connus sont lus |
| Freelance spamme par l'agent | Notifications urgentes uniquement + recap 1x/jour max |
| OAuth Google expire | Composio gere les refresh tokens automatiquement |
