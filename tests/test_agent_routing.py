from src.agent.router import select_model

SONNET = "claude-sonnet-4-6"
HAIKU = "claude-haiku-4-5-20251001"


def test_write_action_uses_sonnet():
    assert select_model("Crée un devis pour ACME") == SONNET
    assert select_model("Envoie le devis à Lory") == SONNET
    assert select_model("Valide le devis DEV-042") == SONNET
    assert select_model("Marque la facture comme payée") == SONNET


def test_short_confirmation_uses_sonnet():
    assert select_model("Oui") == SONNET
    assert select_model("ok") == SONNET
    assert select_model("vas-y") == SONNET


def test_analytical_query_uses_sonnet():
    assert select_model("Analyse mes dépenses des 3 derniers mois") == SONNET
    assert select_model("Récap de la trésorerie") == SONNET


def test_long_confirmation_with_conditions_uses_sonnet():
    """Regression: phrases that confirm + add conditions used to fall back to
    Haiku because the old verb+object regex didn't match. Haiku then hallucinated
    'Envoyé !' messages without actually calling qonto_send_quote."""
    assert select_model(
        "oui envoie et précise dans le mail que c'est un tarif forfaitaire"
    ) == SONNET
    assert select_model(
        "Envoie à Fanny en précisant dans le mail que nous avons revu le montant"
    ) == SONNET


def test_read_only_uses_haiku():
    assert select_model("Liste mes devis") == HAIKU
    assert select_model("Combien KSA m'a payé ce mois ?") == HAIKU
    assert select_model("Quel est mon solde Qonto") == HAIKU


def test_empty_message_uses_haiku():
    assert select_model("") == HAIKU
