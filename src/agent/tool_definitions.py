"""Schémas des outils exposés à l'agent Claude (données seules, aucune logique)."""

TOOLS = [
    {
        "name": "qonto_client_find",
        "description": (
            "Cherche un client dans Qonto ET dans le registre public français "
            "(recherche-entreprises.api.gouv.fr). Retourne les infos Qonto + SIREN, SIRET, "
            "adresse, TVA et dirigeants depuis le registre public. "
            "Les champs manquants (adresse, TVA) sont automatiquement remplis dans Qonto. "
            "OBLIGATOIRE : utilise cet outil dès qu'on te demande des infos sur un client ou une entreprise. "
            "Ne devine jamais un SIREN ou SIRET."
        ),
        "input_schema": {
            "type": "object",
            "properties": {"name": {"type": "string"}},
            "required": ["name"],
        },
    },
    {
        "name": "qonto_client_create",
        "description": "Create a new Qonto client.",
        "input_schema": {
            "type": "object",
            "properties": {"client_data": {"type": "object"}},
            "required": ["client_data"],
        },
    },
    {
        "name": "qonto_client_update",
        "description": (
            "Update an existing Qonto client (email, phone, address, SIREN, name, IBAN, etc.). "
            "Use this IMMEDIATELY whenever the user provides a contact field for a client — "
            "Qonto is the single source of truth for contact data, contacts must be persisted here, "
            "not just remembered in the conversation. Adding a missing email/phone is routine and does not "
            "require user confirmation; ask only for major changes (renaming the client, changing the SIREN)."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "client_id": {"type": "string"},
                "update_data": {"type": "object"},
            },
            "required": ["client_id", "update_data"],
        },
    },
    {
        "name": "qonto_list_quotes",
        "description": "List quotes with optional filters.",
        "input_schema": {
            "type": "object",
            "properties": {
                "status": {"type": "string"},
                "client_id": {"type": "string"},
                "page": {"type": "integer"},
            },
        },
    },
    {
        "name": "qonto_create_quote",
        "description": (
            "Create a new quote. "
            "BEFORE calling: check the 'Objets récents' block in the system context. "
            "If a quote for the same client with similar amount already exists within the last 10 minutes, "
            "the user is probably confirming SEND, not re-create — call qonto_send_quote instead. "
            "Never pass a 'number' field in quote_data — Qonto auto-generates it."
        ),
        "input_schema": {
            "type": "object",
            "properties": {"quote_data": {"type": "object"}},
            "required": ["quote_data"],
        },
    },
    {
        "name": "qonto_update_quote",
        "description": "Update a draft quote.",
        "input_schema": {
            "type": "object",
            "properties": {
                "quote_id": {"type": "string"},
                "update_data": {"type": "object"},
            },
            "required": ["quote_id", "update_data"],
        },
    },
    {
        "name": "qonto_get_quote",
        "description": "Get a single quote by ID.",
        "input_schema": {
            "type": "object",
            "properties": {"quote_id": {"type": "string"}},
            "required": ["quote_id"],
        },
    },
    {
        "name": "qonto_send_quote",
        "description": (
            "Envoie un devis par email via Qonto. "
            "Seul send_to est obligatoire dans send_data ; email_title et email_body sont optionnels. "
            "Ne demande JAMAIS l'objet de l'email à l'utilisateur : si email_title n'est pas fourni, "
            "Qonto utilise un template par défaut. Si tu veux personnaliser l'objet, génère-le toi-même "
            "au format 'Devis <number> – <client.name>' à partir des données du devis."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "quote_id": {"type": "string"},
                "send_data": {
                    "type": "object",
                    "properties": {
                        "send_to": {
                            "type": "array",
                            "items": {"type": "string"},
                            "description": "Emails destinataires (au moins 1).",
                        },
                        "copy_to_self": {
                            "type": "boolean",
                            "description": "Recevoir une copie dans la boîte Qonto. Défaut true.",
                        },
                        "email_title": {
                            "type": "string",
                            "description": (
                                "Optionnel. Objet de l'email. Ne pas demander à l'utilisateur — "
                                "auto-générer 'Devis <number> – <client.name>' si tu veux le personnaliser, "
                                "sinon omettre."
                            ),
                        },
                        "email_body": {
                            "type": "string",
                            "description": "Optionnel. Corps personnalisé. Sinon Qonto utilise son template.",
                        },
                    },
                    "required": ["send_to"],
                },
            },
            "required": ["quote_id", "send_data"],
        },
    },
    {
        "name": "qonto_validate_quote",
        "description": "Validate a quote and create a draft invoice from it.",
        "input_schema": {
            "type": "object",
            "properties": {"quote_id": {"type": "string"}},
            "required": ["quote_id"],
        },
    },
    {
        "name": "qonto_list_invoices",
        "description": "List invoices with optional filters.",
        "input_schema": {
            "type": "object",
            "properties": {
                "status": {"type": "string"},
                "client_id": {"type": "string"},
                "page": {"type": "integer"},
            },
        },
    },
    {
        "name": "qonto_create_invoice",
        "description": (
            "Create a new draft invoice. "
            "BEFORE calling: check the 'Objets récents' block in the system context. "
            "If an invoice for the same client with similar amount already exists within the last 10 minutes, "
            "the user is probably confirming SEND or FINALIZE, not re-create — call qonto_send_invoice "
            "or qonto_finalize_invoice instead. "
            "Never pass a 'number' field in invoice_data — Qonto auto-generates it."
        ),
        "input_schema": {
            "type": "object",
            "properties": {"invoice_data": {"type": "object"}},
            "required": ["invoice_data"],
        },
    },
    {
        "name": "qonto_update_invoice",
        "description": "Update a draft invoice.",
        "input_schema": {
            "type": "object",
            "properties": {
                "invoice_id": {"type": "string"},
                "update_data": {"type": "object"},
            },
            "required": ["invoice_id", "update_data"],
        },
    },
    {
        "name": "qonto_get_invoice",
        "description": "Get a single invoice by ID.",
        "input_schema": {
            "type": "object",
            "properties": {"invoice_id": {"type": "string"}},
            "required": ["invoice_id"],
        },
    },
    {
        "name": "qonto_finalize_invoice",
        "description": "Finalize a draft invoice. IRREVERSIBLE.",
        "input_schema": {
            "type": "object",
            "properties": {"invoice_id": {"type": "string"}},
            "required": ["invoice_id"],
        },
    },
    {
        "name": "qonto_send_invoice",
        "description": (
            "Envoie une facture par email via Qonto. "
            "Seul send_to est obligatoire dans send_data ; email_title et email_body sont optionnels. "
            "Ne demande JAMAIS l'objet de l'email à l'utilisateur : si email_title n'est pas fourni, "
            "Qonto utilise un template par défaut. Si tu veux personnaliser l'objet, génère-le toi-même "
            "au format 'Facture <number> – <client.name>' à partir des données de la facture."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "invoice_id": {"type": "string"},
                "send_data": {
                    "type": "object",
                    "properties": {
                        "send_to": {
                            "type": "array",
                            "items": {"type": "string"},
                            "description": "Emails destinataires (au moins 1).",
                        },
                        "copy_to_self": {
                            "type": "boolean",
                            "description": "Recevoir une copie dans la boîte Qonto. Défaut true.",
                        },
                        "email_title": {
                            "type": "string",
                            "description": (
                                "Optionnel. Objet de l'email. Ne pas demander à l'utilisateur — "
                                "auto-générer 'Facture <number> – <client.name>' si tu veux le personnaliser, "
                                "sinon omettre."
                            ),
                        },
                        "email_body": {
                            "type": "string",
                            "description": "Optionnel. Corps personnalisé. Sinon Qonto utilise son template.",
                        },
                    },
                    "required": ["send_to"],
                },
            },
            "required": ["invoice_id", "send_data"],
        },
    },
    {
        "name": "qonto_cancel_invoice",
        "description": "Cancel a finalized invoice. IRREVERSIBLE — generates a credit note.",
        "input_schema": {
            "type": "object",
            "properties": {"invoice_id": {"type": "string"}},
            "required": ["invoice_id"],
        },
    },
    {
        "name": "qonto_mark_invoice_paid",
        "description": "Mark an invoice as paid.",
        "input_schema": {
            "type": "object",
            "properties": {"invoice_id": {"type": "string"}},
            "required": ["invoice_id"],
        },
    },
    {
        "name": "qonto_product_find",
        "description": (
            "Cherche un article dans la bibliothèque Qonto par titre (recherche fuzzy côté Qonto). "
            "Renvoie tous les articles dont le nom matche."
        ),
        "input_schema": {
            "type": "object",
            "properties": {"name": {"type": "string"}},
            "required": ["name"],
        },
    },
    {
        "name": "qonto_product_create",
        "description": (
            "Crée un article dans la bibliothèque Qonto, OU retourne l'article existant si "
            "un article du même titre existe déjà (vérification anti-doublon automatique côté code, "
            "comparaison normalisée sans accents et casse ignorée). "
            "La réponse contient un champ `existed: true|false` qui dit si l'article a été créé "
            "ou retrouvé. Utilise cet outil dès que tu dois ajouter un article au catalogue d'un "
            "devis/facture : il garantit qu'il n'y aura pas de doublon dans la bibliothèque."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "title": {
                    "type": "string",
                    "description": "Titre de l'article (ex: 'Étalonnage', 'Tournage', 'Cadreur').",
                },
                "unit_price_value": {
                    "type": "string",
                    "description": ("Prix unitaire HT en euros, chaîne sans symbole € (ex: '650.00', '1500')."),
                },
                "vat_rate": {
                    "type": "string",
                    "description": (
                        "Taux de TVA en décimal (ex: '0.20' pour 20%, '0.085' pour 8.5%, '0' pour exonéré). "
                        "OPTIONNEL : laisse-le vide pour appliquer automatiquement le taux habituel de "
                        "l'utilisateur (déduit de ses articles Qonto, comme l'IBAN). Ne le renseigne QUE si "
                        "l'utilisateur a précisé un taux. Ne devine jamais un taux."
                    ),
                },
                "product_type": {
                    "type": "string",
                    "enum": ["service", "good"],
                    "description": (
                        "'service' pour une prestation (tournage, conseil…), 'good' pour un bien matériel."
                    ),
                },
                "currency": {
                    "type": "string",
                    "description": "Devise ISO (défaut 'EUR').",
                },
                "unit": {
                    "type": "string",
                    "description": (
                        "Unité optionnelle, à choisir selon la nature de l'article : 'day' (jour), "
                        "'hour' (heure), 'unit' (à l'unité / forfait), 'kilogram'/'gram' (poids), "
                        "'meter'/'square_meter', 'liter', 'week'/'month'/'year', 'number_of_articles'. "
                        "Omets ce champ si rien ne convient — n'invente pas d'autre valeur."
                    ),
                },
                "description": {
                    "type": "string",
                    "description": "Description longue optionnelle de l'article.",
                },
            },
            "required": ["title", "unit_price_value", "product_type"],
        },
    },
    {
        "name": "qonto_pending_payments",
        "description": "Calculate total pending payments.",
        "input_schema": {"type": "object", "properties": {}},
    },
    {
        "name": "save_memo",
        "description": "Save text to tenant vector memory.",
        "input_schema": {
            "type": "object",
            "properties": {"text": {"type": "string"}},
            "required": ["text"],
        },
    },
    {
        "name": "search_memo",
        "description": "Search tenant vector memory.",
        "input_schema": {
            "type": "object",
            "properties": {"query": {"type": "string"}},
            "required": ["query"],
        },
    },
    {
        "name": "export_data",
        "description": (
            "Exporte toutes les données du tenant (memos et conversations) dans un fichier ZIP envoyé via Telegram."
        ),
        "input_schema": {"type": "object", "properties": {}},
    },
]
