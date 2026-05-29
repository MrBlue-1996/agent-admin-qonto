"""Charge les procédures (« skills ») de l'agent depuis ``src/agent/skills/*/SKILL.md``.

Chaque skill est un dossier contenant un fichier ``SKILL.md`` : un frontmatter YAML
minimal (``name`` + ``description`` = « quand l'utiliser ») suivi du corps de la
procédure en markdown.

``SKILLS_BLOCK`` est construit **une seule fois à l'import** (même esprit que
``_TOOLS_CACHED`` dans ``loop.py``) : c'est le catalogue concaténé de toutes les
procédures, injecté tel quel dans le bloc système mis en cache. Tout est tolérant
aux erreurs — un dossier absent, un fichier illisible ou sans frontmatter ne doit
jamais empêcher l'agent de démarrer.
"""

from __future__ import annotations

import logging
from pathlib import Path

logger = logging.getLogger(__name__)

_SKILLS_DIR = Path(__file__).parent / "skills"

# Indicateurs YAML de valeur « en bloc » (multi-lignes) : on garde le texte tel quel.
_BLOCK_SCALAR_INDICATORS = {"|", ">", "|-", ">-", "|+", ">+"}


def _parse_frontmatter(text: str) -> tuple[dict[str, str], str]:
    """Renvoie ``(métadonnées, corps)`` à partir du contenu d'un ``SKILL.md``.

    Parseur volontairement minimal : on ne gère que ce dont les skills ont besoin —
    des clés de premier niveau (``name:`` / ``description:``), en valeur sur une
    ligne ou en bloc scalaire (``|``, ``>``…). Cela évite une dépendance YAML et
    reste robuste tant que le frontmatter des skills reste simple.
    """
    if not text.startswith("---"):
        return {}, text
    parts = text.split("---", 2)
    if len(parts) < 3:
        return {}, text

    frontmatter, body = parts[1], parts[2]
    meta: dict[str, str] = {}
    current_key: str | None = None
    buffer: list[str] = []

    def _flush() -> None:
        nonlocal current_key, buffer
        if current_key is not None:
            meta[current_key] = " ".join(buffer).strip()
        current_key, buffer = None, []

    for line in frontmatter.splitlines():
        stripped = line.strip()
        is_top_level = bool(stripped) and not line[:1].isspace() and ":" in stripped
        if is_top_level:
            _flush()
            key, _, value = stripped.partition(":")
            value = value.strip()
            if value in _BLOCK_SCALAR_INDICATORS:
                current_key = key.strip()  # la valeur arrive sur les lignes suivantes
            else:
                meta[key.strip()] = value
        elif current_key is not None and stripped:
            buffer.append(stripped)
    _flush()

    return meta, body.strip()


def _build_skills_block() -> str:
    """Concatène tous les ``SKILL.md`` présents en un seul catalogue de procédures."""
    if not _SKILLS_DIR.is_dir():
        return ""

    sections: list[str] = []
    for skill_dir in sorted(p for p in _SKILLS_DIR.iterdir() if p.is_dir()):
        skill_file = skill_dir / "SKILL.md"
        if not skill_file.is_file():
            continue
        try:
            raw = skill_file.read_text(encoding="utf-8").strip()
        except OSError:
            logger.warning("skills_loader: lecture impossible de %s", skill_file)
            continue
        if not raw:
            continue

        meta, body = _parse_frontmatter(raw)
        name = meta.get("name") or skill_dir.name
        when = meta.get("description", "").strip()

        header = f"### Procédure : {name}"
        if when:
            header += f"\nQuand l'utiliser : {when}"
        sections.append(f"{header}\n\n{body}" if body else header)

    if not sections:
        return ""

    intro = (
        "PROCÉDURES (SKILLS)\n"
        "Marches à suivre détaillées pour certaines tâches. Quand une demande correspond au "
        "« Quand l'utiliser » d'une procédure ci-dessous, tu DOIS la suivre étape par étape "
        "(résolution des infos, formats, confirmations). Ces procédures complètent les règles "
        "générales ; en cas de doute, la procédure prime sur ton intuition."
    )
    return intro + "\n\n" + "\n\n---\n\n".join(sections)


SKILLS_BLOCK: str = _build_skills_block()
