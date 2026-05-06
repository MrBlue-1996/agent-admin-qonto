"""Best-effort JSON-object extraction from a Haiku free-form completion.

Haiku may return any of these shapes:
    - clean JSON: ``{"a": 1}``
    - JSON inside a markdown fence: ``` ```json\\n{...}\\n``` ```
    - JSON prefixed by prose: ``Here's the data: {...}``
    - no JSON at all (a clarifying question, refusal, or empty completion)

`parse_haiku_json` returns the first parsed JSON *object* (dict) it can
recover, or ``None`` when no object can be extracted. The caller decides
whether a missing object is normal (skip silently) or worth a warning.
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
