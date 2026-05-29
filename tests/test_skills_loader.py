"""Tests du chargeur de skills et de son branchement dans le prompt système."""

from src.agent.loop import _STATIC_SYSTEM_TEXT, _build_system_blocks
from src.agent.skills_loader import SKILLS_BLOCK, _parse_frontmatter
from src.agent.system_prompt import SYSTEM_PROMPT


def test_parse_frontmatter_extracts_name_and_block_description():
    text = "---\nname: demo-skill\ndescription: >-\n  Ligne une.\n  Ligne deux.\n---\n\n# Corps\n\nDu contenu."
    meta, body = _parse_frontmatter(text)
    assert meta["name"] == "demo-skill"
    assert meta["description"] == "Ligne une. Ligne deux."
    assert body == "# Corps\n\nDu contenu."


def test_parse_frontmatter_single_line_value():
    meta, body = _parse_frontmatter("---\nname: x\ndescription: une phrase\n---\ncorps")
    assert meta == {"name": "x", "description": "une phrase"}
    assert body == "corps"


def test_parse_frontmatter_without_frontmatter_returns_raw_body():
    meta, body = _parse_frontmatter("pas de frontmatter ici")
    assert meta == {}
    assert body == "pas de frontmatter ici"


def test_skills_block_contains_client_creation_skill():
    # Le skill creer-nouveau-client doit être chargé, avec son « quand l'utiliser »
    # et des éléments clés de la procédure (outils réels appelés).
    assert SKILLS_BLOCK, "SKILLS_BLOCK ne doit pas être vide : au moins un skill existe"
    assert "creer-nouveau-client" in SKILLS_BLOCK
    assert "Quand l'utiliser" in SKILLS_BLOCK
    assert "qonto_client_create" in SKILLS_BLOCK
    assert "qonto_client_find" in SKILLS_BLOCK


def test_skills_block_contains_article_creation_skill():
    # Le skill creer-article-qonto doit être chargé, avec les outils réels qu'il appelle.
    assert "creer-article-qonto" in SKILLS_BLOCK
    assert "qonto_product_find" in SKILLS_BLOCK
    assert "qonto_product_create" in SKILLS_BLOCK


def test_skills_block_contains_quote_creation_skill():
    # Le skill orchestrateur devis est chargé et appelle qonto_create_quote.
    assert "creer-devis-qonto" in SKILLS_BLOCK
    assert "qonto_create_quote" in SKILLS_BLOCK


def test_skills_block_folded_into_static_system_text():
    # Les skills sont fusionnés dans le bloc système statique (pas un bloc séparé),
    # pour ne pas ajouter un 5e point de cache.
    assert SKILLS_BLOCK in _STATIC_SYSTEM_TEXT
    assert _STATIC_SYSTEM_TEXT.startswith(SYSTEM_PROMPT)


def test_first_system_block_carries_skills_and_single_cache_breakpoint():
    blocks = _build_system_blocks(None, "")
    # Sans profil ni dynamique : un seul bloc, qui porte le prompt statique + skills.
    assert len(blocks) == 1
    assert blocks[0]["text"] == _STATIC_SYSTEM_TEXT
    assert "creer-nouveau-client" in blocks[0]["text"]
    assert blocks[0]["cache_control"] == {"type": "ephemeral"}


def test_system_blocks_keep_at_most_two_cached_breakpoints():
    # Avec profil + dynamique : 3 blocs. Les 2 premiers cachés (statique, profil),
    # le 3e (dynamique) non caché. Les skills n'ajoutent AUCUN breakpoint.
    blocks = _build_system_blocks("Profil business du tenant: {}", "refs + rag")
    assert len(blocks) == 3
    cached = [b for b in blocks if "cache_control" in b]
    assert len(cached) == 2
    assert "creer-nouveau-client" in blocks[0]["text"]
    assert "cache_control" not in blocks[2]
