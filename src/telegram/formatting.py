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

Also exposes ``extract_buttons_and_strip`` to pull `[ref:qonto_*]` markers out
of the agent's text and turn the ones that carry a URL into Telegram CTA
buttons. Run it BEFORE ``format_agent_text`` so the markers don't reach HTML
escaping.
"""

import html
import re

from telegram import InlineKeyboardButton

from src.agent.context import _REF_PATTERN

_PLACEHOLDER = "\x00FMT{}\x00"

_QUOTE_TOOLS = frozenset({
    "qonto_create_quote",
    "qonto_update_quote",
    "qonto_send_quote",
    "qonto_validate_quote",
})

_INVOICE_TOOLS = frozenset({
    "qonto_create_invoice",
    "qonto_update_invoice",
    "qonto_finalize_invoice",
    "qonto_send_invoice",
    "qonto_cancel_invoice",
    "qonto_mark_invoice_paid",
})

_RE_BLANK_LINES = re.compile(r"\n{3,}")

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


def _button_label(tool: str, number: str | None) -> str | None:
    if tool in _QUOTE_TOOLS:
        return f"Voir le devis N°{number}" if number else "Voir le devis"
    if tool in _INVOICE_TOOLS:
        return f"Voir la facture N°{number}" if number else "Voir la facture"
    return None


def extract_buttons_and_strip(text: str) -> tuple[str, list[InlineKeyboardButton]]:
    """Strip `[ref:qonto_*]` markers from `text` and build CTA buttons for the
    refs that carry a URL.

    The refs are internal metadata used by the agent context layer; they must
    not reach the user. When a ref carries a viewable URL (quote/invoice), we
    turn it into an `InlineKeyboardButton` for the Telegram message's
    `reply_markup`. URLs are deduped — multiple writes on the same object
    yield a single button.
    """
    seen_urls: set[str] = set()
    buttons: list[InlineKeyboardButton] = []

    def collect(m: re.Match) -> str:
        tool = m.group("tool")
        url = (m.group("url") or "").strip()
        number = m.group("number")
        if number:
            number = number.strip()
        if (
            url
            and url not in seen_urls
            and (url.startswith("http://") or url.startswith("https://"))
        ):
            label = _button_label(tool, number)
            if label:
                seen_urls.add(url)
                buttons.append(InlineKeyboardButton(label, url=url))
        return ""

    cleaned = _REF_PATTERN.sub(collect, text)
    cleaned = _RE_BLANK_LINES.sub("\n\n", cleaned).rstrip()
    return cleaned, buttons
