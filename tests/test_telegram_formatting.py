from src.telegram.formatting import extract_buttons_and_strip, format_agent_text


def test_bold_double_star():
    assert format_agent_text("**Agent**") == "<b>Agent</b>"


def test_bold_double_underscore():
    assert format_agent_text("__Agent__") == "<b>Agent</b>"


def test_italic_single_star():
    assert format_agent_text("c'est *facile* aujourd'hui") == "c'est <i>facile</i> aujourd'hui"


def test_italic_single_underscore_word_boundary():
    assert format_agent_text("voici _italic_ ici") == "voici <i>italic</i> ici"


def test_italic_underscore_does_not_match_in_identifier():
    # snake_case identifiers must NOT be parsed as italic.
    assert format_agent_text("la fonction snake_case_name est utile") == (
        "la fonction snake_case_name est utile"
    )


def test_inline_code():
    assert format_agent_text("utilise `search_memo` pour ça") == (
        "utilise <code>search_memo</code> pour ça"
    )


def test_code_block_with_lang_hint():
    out = format_agent_text("```python\nx = 1\n```")
    assert out == "<pre>x = 1</pre>"


def test_code_block_without_lang_hint():
    out = format_agent_text("```\nhello world\n```")
    assert out == "<pre>hello world</pre>"


def test_link_https():
    assert format_agent_text("[Qonto](https://qonto.com)") == (
        '<a href="https://qonto.com">Qonto</a>'
    )


def test_link_http():
    assert format_agent_text("[Local](http://localhost:8080)") == (
        '<a href="http://localhost:8080">Local</a>'
    )


def test_link_javascript_scheme_is_left_literal():
    out = format_agent_text("[evil](javascript:alert(1))")
    # No <a> tag must be generated for non-http(s) schemes.
    assert "<a" not in out
    assert "javascript:" in out


def test_link_with_query_string_escapes_ampersand():
    out = format_agent_text("[Lien](https://x.com/?a=1&b=2)")
    assert out == '<a href="https://x.com/?a=1&amp;b=2">Lien</a>'


def test_header_h1_to_bold():
    assert format_agent_text("# Titre") == "<b>Titre</b>"


def test_header_h3_to_bold():
    assert format_agent_text("### Sous-titre") == "<b>Sous-titre</b>"


def test_list_dash_to_bullet():
    out = format_agent_text("- pomme\n- poire")
    assert out == "• pomme\n• poire"


def test_list_star_to_bullet():
    out = format_agent_text("* item")
    assert out == "• item"


def test_html_special_chars_are_escaped():
    out = format_agent_text("Tom & Jerry < Bob > 0")
    assert out == "Tom &amp; Jerry &lt; Bob &gt; 0"


def test_html_inside_inline_code_is_escaped():
    out = format_agent_text("regarde `<script>alert(1)</script>`")
    assert "<code>&lt;script&gt;alert(1)&lt;/script&gt;</code>" in out


def test_plain_text_passthrough():
    text = "Bonjour, comment vas-tu aujourd'hui ?"
    assert format_agent_text(text) == text


def test_realistic_mix_from_screenshot():
    # Reproduit le scenario de la capture utilisateur : reponse agent qui cite
    # un nom d'outil et utilise du gras, avec un lien hypertexte.
    text = (
        "Je pourrai alors la retrouver avec `search_memo`.\n\n"
        "**Important** : voir le [guide Qonto](https://qonto.com/guide)."
    )
    out = format_agent_text(text)
    assert "<code>search_memo</code>" in out
    assert "<b>Important</b>" in out
    assert '<a href="https://qonto.com/guide">guide Qonto</a>' in out
    # Pas de markdown brut residuel.
    assert "**" not in out
    assert "`" not in out
    assert "](" not in out


def test_empty_string():
    assert format_agent_text("") == ""


def test_lone_asterisk_is_not_italic():
    # Edge case: un * isole ne doit pas casser le rendu.
    assert format_agent_text("a * b") == "a * b"


def test_link_label_is_html_escaped():
    out = format_agent_text("[A & B](https://x.com)")
    assert out == '<a href="https://x.com">A &amp; B</a>'


# ── extract_buttons_and_strip ───────────────────────────────────────


def test_strip_ref_with_url_creates_button():
    text = "Devis créé.\n[ref:qonto_create_quote id=q-1, number=D-2026-015, url=https://q.qonto.com/q-1]"
    cleaned, buttons = extract_buttons_and_strip(text)
    assert cleaned == "Devis créé."
    assert len(buttons) == 1
    assert buttons[0].text == "Voir le devis N°D-2026-015"
    assert buttons[0].url == "https://q.qonto.com/q-1"


def test_strip_invoice_ref_with_url_creates_invoice_button():
    text = "Facture créée.\n[ref:qonto_create_invoice id=inv-1, number=FA-001, url=https://q.qonto.com/inv-1]"
    cleaned, buttons = extract_buttons_and_strip(text)
    assert cleaned == "Facture créée."
    assert len(buttons) == 1
    assert buttons[0].text == "Voir la facture N°FA-001"
    assert buttons[0].url == "https://q.qonto.com/inv-1"


def test_strip_ref_without_url_creates_no_button():
    # Client refs have no viewable URL on the Qonto API.
    text = "Client créé.\n[ref:qonto_client_create id=c-1]"
    cleaned, buttons = extract_buttons_and_strip(text)
    assert cleaned == "Client créé."
    assert buttons == []


def test_strip_ref_client_with_number_but_no_url_creates_no_button():
    text = "[ref:qonto_client_update id=c-1, number=CLT-007]"
    cleaned, buttons = extract_buttons_and_strip(text)
    assert cleaned == ""
    assert buttons == []


def test_strip_multiple_refs_dedupes_buttons_by_url():
    # qonto_update_quote then qonto_send_quote on the same quote — same URL,
    # so we should produce a single button.
    text = (
        "[ref:qonto_update_quote id=q-1, number=D-2026-015, url=https://q.qonto.com/q-1] "
        "[ref:qonto_send_quote id=q-1, number=D-2026-015, url=https://q.qonto.com/q-1]"
    )
    cleaned, buttons = extract_buttons_and_strip(text)
    assert cleaned == ""
    assert len(buttons) == 1


def test_strip_refs_from_screenshot_scenario():
    # Reproduit le bas du message de la capture utilisateur : 5 refs collés
    # (product, client, client_update, deux create_quote avec URL).
    text = (
        "Les liens sont cliquables directement depuis Telegram ! 🎉\n"
        "[ref:qonto_product_create id=019dfa85-8b5d-73eb-96f1-f7a90c686800] "
        "[ref:qonto_client_create id=019dfa85-b1a1-7931-adc4-694c1f29ae0a] "
        "[ref:qonto_client_update id=019dfa85-b1a1-7931-adc4-694c1f29ae0a] "
        "[ref:qonto_create_quote id=019dfa85-fb97-7d27-bf40-3bc8b0e33eec, number=D-2026-015, url=https://q.qonto.com/q-15] "
        "[ref:qonto_create_quote id=019dfa86-7c08-60d1-6f758-d1e7745, number=D-2026-016, url=https://q.qonto.com/q-16]"
    )
    cleaned, buttons = extract_buttons_and_strip(text)
    assert cleaned == "Les liens sont cliquables directement depuis Telegram ! 🎉"
    assert len(buttons) == 2
    assert buttons[0].text == "Voir le devis N°D-2026-015"
    assert buttons[0].url == "https://q.qonto.com/q-15"
    assert buttons[1].text == "Voir le devis N°D-2026-016"
    assert buttons[1].url == "https://q.qonto.com/q-16"


def test_strip_refs_skips_non_http_url():
    # A hostile URL scheme must not produce a button. The marker is still stripped.
    text = "[ref:qonto_create_quote id=q-1, number=D-1, url=javascript:alert(1)]"
    cleaned, buttons = extract_buttons_and_strip(text)
    assert cleaned == ""
    assert buttons == []


def test_strip_refs_leaves_no_trailing_blank_line():
    text = "Texte\n[ref:qonto_create_quote id=q-1, number=D-1, url=https://q.qonto.com/q-1]"
    cleaned, _ = extract_buttons_and_strip(text)
    assert cleaned == "Texte"
    assert not cleaned.endswith("\n")


def test_strip_refs_collapses_excess_blank_lines():
    text = (
        "Avant\n\n"
        "[ref:qonto_create_quote id=q-1, number=D-1, url=https://q.qonto.com/q-1]\n\n"
        "Après"
    )
    cleaned, _ = extract_buttons_and_strip(text)
    # No more than two consecutive newlines.
    assert "\n\n\n" not in cleaned
    assert "Avant" in cleaned and "Après" in cleaned


def test_format_agent_text_after_strip_is_clean():
    # Bout-en-bout : extract_buttons_and_strip puis format_agent_text ne doit
    # laisser aucun marqueur ref dans le HTML final.
    text = (
        "**Devis créé** : [D-2026-015](https://q.qonto.com/q-15)\n"
        "[ref:qonto_create_quote id=q-1, number=D-2026-015, url=https://q.qonto.com/q-15]"
    )
    cleaned, buttons = extract_buttons_and_strip(text)
    out = format_agent_text(cleaned)
    assert "[ref:" not in out
    assert "qonto_create_quote" not in out
    assert "<b>Devis créé</b>" in out
    assert '<a href="https://q.qonto.com/q-15">D-2026-015</a>' in out
    assert len(buttons) == 1


def test_extract_no_refs_returns_text_unchanged_and_empty_buttons():
    text = "Bonjour, comment vas-tu ?"
    cleaned, buttons = extract_buttons_and_strip(text)
    assert cleaned == "Bonjour, comment vas-tu ?"
    assert buttons == []


def test_strip_refs_does_not_match_unrelated_brackets():
    text = "[autre:chose id=x] reste tel quel"
    cleaned, _ = extract_buttons_and_strip(text)
    assert cleaned == "[autre:chose id=x] reste tel quel"
