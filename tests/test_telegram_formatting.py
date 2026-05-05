from src.telegram.formatting import format_agent_text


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
