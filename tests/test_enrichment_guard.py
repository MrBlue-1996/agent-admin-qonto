from src.agent.enrichment_guard import should_enrich_client, should_enrich_tenant

# ── fillers and short messages ───────────────────────────────────────


def test_filler_messages_skip_both():
    for msg in ["merci", "ok", "oui", "non", "parfait", "👍", "Merci !", "  ok  ", ""]:
        assert should_enrich_tenant(msg) is False, f"tenant: {msg!r}"
        assert should_enrich_client(msg) is False, f"client: {msg!r}"


def test_empty_or_whitespace_skips_both():
    for msg in ["", "   ", "\n\n"]:
        assert should_enrich_tenant(msg) is False
        assert should_enrich_client(msg) is False


# ── tenant enrichment ────────────────────────────────────────────────


def test_tenant_enrich_on_business_word():
    assert should_enrich_tenant("mon TJM c'est 600 euros par jour") is True
    assert should_enrich_tenant("je suis freelance dev fullstack") is True
    assert should_enrich_tenant("nouvelle mission pour la semaine prochaine") is True


def test_tenant_no_enrich_when_no_business_word():
    assert should_enrich_tenant("comment ça va aujourd'hui ?") is False
    assert should_enrich_tenant("j'ai mangé une pomme ce matin") is False


def test_tenant_no_enrich_when_only_proper_noun():
    # Proper noun without business word -> client_enrichment yes, tenant no.
    assert should_enrich_tenant("Marie a payé hier soir") is False


# ── client enrichment ───────────────────────────────────────────────


def test_client_enrich_on_proper_noun():
    assert should_enrich_client("Marie a payé hier") is True
    assert should_enrich_client("envoie un devis à Acme Corp") is True


def test_client_no_enrich_when_only_leading_capital():
    # First word capitalised (sentence-start) doesn't count.
    assert should_enrich_client("Bonjour comment ça va ?") is False
    assert should_enrich_client("Salut tout le monde") is False


def test_client_no_enrich_on_business_word_without_name():
    assert should_enrich_client("mon TJM est de 500 euros") is False


# ── combined ─────────────────────────────────────────────────────────


def test_full_business_sentence_triggers_both():
    msg = "j'ai une nouvelle cliente Marie Dupont qui veut un devis"
    assert should_enrich_tenant(msg) is True
    assert should_enrich_client(msg) is True


def test_short_business_message_still_triggers_tenant():
    # "TJM 600" is short but contains a business word — worth enriching.
    assert should_enrich_tenant("TJM 600") is True
