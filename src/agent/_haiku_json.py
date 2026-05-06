"""Helpers to call Haiku in extraction mode and parse its response.

`parse_haiku_json` recovers a JSON object from Haiku's output, tolerating
the four shapes seen in prod: clean JSON, fenced JSON, prose-prefixed
JSON, and no JSON at all (returns ``None``).

`format_conversation_for_extraction` flattens a chat-style message list
into a labelled transcript. Used to pass a conversation excerpt as
*data to analyse* inside a single user turn — Haiku otherwise sees the
list as live chat history and continues the dialogue (asking the user
questions, apologising, etc.) instead of extracting facts.
"""

from __future__ import annotations

import json
from typing import Any


def parse_haiku_json(text: str | None) -> dict[str, Any] | None:
    """Extract the first JSON object from a Haiku response, tolerant to noise."""
    if not text:
        return None
    stripped = text.strip()
    if not stripped:
        return None

    parsed = _try_parse(stripped)
    if parsed is not None:
        return parsed

    if stripped.startswith("```"):
        first_nl = stripped.find("\n")
        if first_nl != -1:
            inner = stripped[first_nl + 1 :]
            close = inner.rfind("```")
            if close != -1:
                inner = inner[:close]
            inner = inner.strip()
            parsed = _try_parse(inner)
            if parsed is not None:
                return parsed

    return _scan_for_balanced_object(stripped)


def _try_parse(text: str) -> dict[str, Any] | None:
    try:
        result = json.loads(text)
    except json.JSONDecodeError:
        return None
    return result if isinstance(result, dict) else None


def format_conversation_for_extraction(conversation: list[dict]) -> str:
    """Render chat messages as a labelled transcript for an extraction prompt."""
    lines = []
    for msg in conversation:
        role = str(msg.get("role", "?")).upper()
        content = msg.get("content", "")
        if isinstance(content, list):
            content = " ".join(
                str(part.get("text", ""))
                for part in content
                if isinstance(part, dict) and part.get("type") == "text"
            )
        lines.append(f"[{role}] {content}")
    return "\n".join(lines)


def _scan_for_balanced_object(text: str) -> dict[str, Any] | None:
    start = text.find("{")
    if start == -1:
        return None

    depth = 0
    in_string = False
    escape = False
    for i in range(start, len(text)):
        ch = text[i]
        if escape:
            escape = False
            continue
        if in_string:
            if ch == "\\":
                escape = True
            elif ch == '"':
                in_string = False
            continue
        if ch == '"':
            in_string = True
        elif ch == "{":
            depth += 1
        elif ch == "}":
            depth -= 1
            if depth == 0:
                return _try_parse(text[start : i + 1])
    return None
