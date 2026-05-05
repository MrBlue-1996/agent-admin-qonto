from src.agent.router import is_write_action, select_model


def test_write_action_uses_sonnet():
    assert select_model("Crée un devis pour ACME") == "claude-sonnet-4-6"
    assert select_model("Envoie le devis à Lory") == "claude-sonnet-4-6"
    assert select_model("Valide le devis DEV-042") == "claude-sonnet-4-6"
    assert select_model("Marque la facture comme payée") == "claude-sonnet-4-6"


def test_short_confirmation_uses_sonnet():
    assert select_model("Oui") == "claude-sonnet-4-6"
    assert select_model("ok") == "claude-sonnet-4-6"
    assert select_model("vas-y") == "claude-sonnet-4-6"


def test_analytical_query_uses_sonnet():
    assert select_model("Analyse mes dépenses des 3 derniers mois") == "claude-sonnet-4-6"
    assert select_model("Récap de la trésorerie") == "claude-sonnet-4-6"


def test_read_only_uses_haiku():
    assert select_model("Liste mes devis") == "claude-haiku-4-5-20251001"
    assert select_model("Combien KSA m'a payé ce mois ?") == "claude-haiku-4-5-20251001"
    assert select_model("Quel est mon solde Qonto") == "claude-haiku-4-5-20251001"


def test_empty_message_uses_haiku():
    assert select_model("") == "claude-haiku-4-5-20251001"


def test_is_write_action():
    assert is_write_action("Crée un devis pour ACME") is True
    assert is_write_action("envoie la facture") is True
    assert is_write_action("Oui") is True
    assert is_write_action("liste mes devis") is False
    assert is_write_action("combien j'ai sur le compte") is False
