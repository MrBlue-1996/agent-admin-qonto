"""Tests for entity extraction from French business text."""

from datetime import date

import pytest

from src.rag.entity_detector import extract_entities, should_index


class TestShouldIndexUnchanged:
    def test_short_no_entity(self):
        assert should_index("ok merci") is False

    def test_short_with_entity(self):
        assert should_index("facture 500€") is True

    def test_long_message(self):
        assert should_index("un message assez long sans entité particulière") is True


class TestAmountExtraction:
    def test_euro_sign(self):
        assert extract_entities("virement de 500€") == {
            "amount": 500.0,
            "currency": "EUR",
        }

    def test_euro_sign_spaced(self):
        assert extract_entities("virement de 500 €") == {
            "amount": 500.0,
            "currency": "EUR",
        }

    def test_euros_word(self):
        assert extract_entities("budget de 500 euros") == {
            "amount": 500.0,
            "currency": "EUR",
        }

    def test_eur_code(self):
        assert extract_entities("total 500EUR") == {
            "amount": 500.0,
            "currency": "EUR",
        }

    def test_slang_balles(self):
        assert extract_entities("ça coûte 4000 balles") == {
            "amount": 4000.0,
            "currency": "EUR",
        }

    def test_k_suffix(self):
        result = extract_entities("budget 2.5k€")
        assert result["amount"] == 2500.0
        assert result["currency"] == "EUR"

    def test_k_suffix_comma(self):
        result = extract_entities("budget 2,5k€")
        assert result["amount"] == 2500.0
        assert result["currency"] == "EUR"

    def test_k_suffix_uppercase(self):
        result = extract_entities("budget 1.5K€")
        assert result["amount"] == 1500.0

    def test_thousands_space(self):
        result = extract_entities("facture de 1 500€")
        assert result["amount"] == 1500.0
        assert result["currency"] == "EUR"

    def test_thousands_with_decimals(self):
        result = extract_entities("montant 1 500,00€")
        assert result["amount"] == 1500.0
        assert result["currency"] == "EUR"

    def test_decimal_amount(self):
        result = extract_entities("reste 49,99€")
        assert result["amount"] == pytest.approx(49.99)


class TestCurrencyDetection:
    def test_usd_symbol(self):
        result = extract_entities("prix 200$")
        assert result["currency"] == "USD"
        assert result["amount"] == 200.0

    def test_usd_code(self):
        result = extract_entities("prix 200 USD")
        assert result["currency"] == "USD"

    def test_gbp_symbol(self):
        result = extract_entities("coût 150£")
        assert result["currency"] == "GBP"

    def test_gbp_code(self):
        result = extract_entities("coût 150 GBP")
        assert result["currency"] == "GBP"

    def test_default_eur_for_k(self):
        result = extract_entities("budget 5k")
        assert result["amount"] == 5000.0
        assert result["currency"] == "EUR"


class TestDateExtraction:
    def test_fr_date_dm(self):
        result = extract_entities("rdv le 15/03", today=date(2026, 1, 1))
        assert result["reference_date"] == "2026-03-15"

    def test_fr_date_dmy(self):
        result = extract_entities("livraison 15/03/2026")
        assert result["reference_date"] == "2026-03-15"

    def test_fr_date_dmy_short_year(self):
        result = extract_entities("livraison 15/03/26")
        assert result["reference_date"] == "2026-03-15"

    def test_month_name_with_day(self):
        result = extract_entities("réunion le 15 mars", today=date(2026, 1, 1))
        assert result["reference_date"] == "2026-03-15"

    def test_month_name_with_year(self):
        result = extract_entities("deadline mars 2026")
        assert result["reference_date"] == "2026-03-01"

    def test_demain(self):
        result = extract_entities("on se voit demain", today=date(2026, 5, 3))
        assert result["reference_date"] == "2026-05-04"

    def test_apres_demain(self):
        result = extract_entities("livraison après-demain", today=date(2026, 5, 3))
        assert result["reference_date"] == "2026-05-05"

    def test_semaine_prochaine(self):
        result = extract_entities(
            "on planifie la semaine prochaine", today=date(2026, 5, 3)
        )
        assert result["reference_date"] == "2026-05-04"

    def test_lundi_prochain(self):
        result = extract_entities("réunion lundi prochain", today=date(2026, 5, 3))
        assert result["reference_date"] == "2026-05-04"

    def test_vendredi_prochain(self):
        result = extract_entities("deadline vendredi prochain", today=date(2026, 5, 3))
        assert result["reference_date"] == "2026-05-08"


class TestClientExtraction:
    def test_pour_name(self):
        result = extract_entities("devis pour ACME")
        assert result["client_name"] == "ACME"

    def test_client_name(self):
        result = extract_entities("client Dupont")
        assert result["client_name"] == "Dupont"

    def test_de_name(self):
        result = extract_entities("facture de Martin")
        assert result["client_name"] == "Martin"

    def test_multi_word_name(self):
        result = extract_entities("contrat pour Air France")
        assert result["client_name"] == "Air France"

    def test_chez_name(self):
        result = extract_entities("réunion chez Google")
        assert result["client_name"] == "Google"

    def test_la_societe(self):
        result = extract_entities("devis pour la société Nexus")
        assert result["client_name"] == "Nexus"


class TestEmptyAndCombined:
    def test_no_entities(self):
        assert extract_entities("ok merci à bientôt") == {}

    def test_gibberish(self):
        assert extract_entities("azertyuiop") == {}

    def test_empty_string(self):
        assert extract_entities("") == {}

    def test_combined_entities(self):
        result = extract_entities(
            "devis de 2.5k€ pour ACME livraison 15/03/2026"
        )
        assert result["amount"] == 2500.0
        assert result["currency"] == "EUR"
        assert result["client_name"] == "ACME"
        assert result["reference_date"] == "2026-03-15"

    def test_combined_slang_and_date(self):
        result = extract_entities(
            "ça coûte 4000 balles, faut payer demain",
            today=date(2026, 5, 3),
        )
        assert result["amount"] == 4000.0
        assert result["currency"] == "EUR"
        assert result["reference_date"] == "2026-05-04"
