"""Markdown -> Telegram HTML conversion for agent-generated text.

Telegram's HTML mode supports a small set of tags. This module converts the
markdown that Claude commonly produces into that subset and escapes the rest.
Output must be sent with parse_mode="HTML".

Supported conversions:
  **bold** / __bold__         -> <b>bold</b>
  *italic* / _italic_         -> <i>italic</i>
  `inline code`               -> <code>inline code</code>
  ```block```                 -> <pre>block</pre>
  [label](https://url)        -> <a href="https://url">label</a>
  # / ## Header (line start)  -> <b>Header</b>
  - item / * item (line start)-> • item

Only http(s) URLs are turned into links; other schemes (javascript:, data:, ...)
are left as literal text to avoid handing Telegram a hostile href.
"""

import html
import re

_PLACEHOLDER = "\x00FMT{}\x00"

_RE_CODE_BLOCK = re.compile(r"```([\s\S]*?)```")
_RE_INLINE_CODE = re.compile(r"`([^`\n]+)`")
_RE_LINK = re.compile(r"\[([^\]\n]+)\]\(([^)\n]+)\)")
_RE_HEADER = re.compile(r"^#{1,6}\s+(.+)$", re.MULTILINE)
_RE_BOLD_STAR = re.compile(r"\*\*([^\n*]+?)\*\*")
_RE_BOLD_UNDERSCORE = re.compile(r"__([^\n_]+?)__")
_RE_ITALIC_STAR = re.compile(r"(?<![*\w])\*([^\n*]+?)\*(?!\w)")
_RE_ITALIC_UNDERSCORE = re.compile(r"(?<![_\w])_([^\n_]+?)_(?![_\w])")
_RE_LIST = re.compile(r"^[-*]\s+", re.MULTILINE)


def _strip_lang_hint(block: str) -> str:
    if "\n" not in block:
        return block
    first, rest = block.split("\n", 1)
    stripped = first.strip()
    # A lang hint is a single token on the first line (e.g. "python", "json").
    if stripped and not any(c.isspace() for c in stripped):
        return rest
    return block


def format_agent_text(text: str) -> str:
    """Convert markdown in `text` to Telegram-flavored HTML."""
    placeholders: list[str] = []

    def stash(content: str) -> str:
        placeholders.append(content)
        return _PLACEHOLDER.format(len(placeholders) - 1)

    def code_block(m: re.Match) -> str:
        inner = _strip_lang_hint(m.group(1)).strip("\n")
        return stash(f"<pre>{html.escape(inner)}</pre>")

    def inline_code(m: re.Match) -> str:
        return stash(f"<code>{html.escape(m.group(1))}</code>")

    def link(m: re.Match) -> str:
        label, url = m.group(1), m.group(2).strip()
        if not (url.startswith("http://") or url.startswith("https://")):
            return m.group(0)
        return stash(
            f'<a href="{html.escape(url, quote=True)}">{html.escape(label)}</a>'
        )

    text = _RE_CODE_BLOCK.sub(code_block, text)
    text = _RE_INLINE_CODE.sub(inline_code, text)
    text = _RE_LINK.sub(link, text)

    text = html.escape(text, quote=False)

    text = _RE_HEADER.sub(lambda m: f"<b>{m.group(1)}</b>", text)
    text = _RE_BOLD_STAR.sub(r"<b>\1</b>", text)
    text = _RE_BOLD_UNDERSCORE.sub(r"<b>\1</b>", text)
    text = _RE_ITALIC_STAR.sub(r"<i>\1</i>", text)
    text = _RE_ITALIC_UNDERSCORE.sub(r"<i>\1</i>", text)
    text = _RE_LIST.sub("• ", text)

    for idx, content in enumerate(placeholders):
        text = text.replace(_PLACEHOLDER.format(idx), content, 1)

    return text
