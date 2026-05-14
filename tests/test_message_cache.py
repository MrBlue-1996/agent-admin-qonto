"""Tests for the message-cache breakpoint helper in agent loop."""

from src.agent.loop import _with_message_cache_breakpoint


def test_empty_messages_returns_empty():
    assert _with_message_cache_breakpoint([]) == []


def test_string_content_gets_wrapped_with_cache():
    result = _with_message_cache_breakpoint([{"role": "user", "content": "hi"}])
    assert result == [
        {
            "role": "user",
            "content": [{"type": "text", "text": "hi", "cache_control": {"type": "ephemeral"}}],
        }
    ]


def test_list_content_marks_only_last_block():
    msgs = [
        {
            "role": "user",
            "content": [
                {"type": "tool_result", "tool_use_id": "x", "content": "a"},
                {"type": "tool_result", "tool_use_id": "y", "content": "b"},
            ],
        }
    ]
    result = _with_message_cache_breakpoint(msgs)
    assert result[0]["content"][0] == {"type": "tool_result", "tool_use_id": "x", "content": "a"}
    assert result[0]["content"][1] == {
        "type": "tool_result",
        "tool_use_id": "y",
        "content": "b",
        "cache_control": {"type": "ephemeral"},
    }


def test_does_not_mutate_input():
    msgs = [{"role": "user", "content": "hi"}]
    _with_message_cache_breakpoint(msgs)
    assert msgs == [{"role": "user", "content": "hi"}]


def test_only_last_message_is_marked():
    msgs = [
        {"role": "user", "content": "first"},
        {"role": "assistant", "content": "ok"},
        {"role": "user", "content": "second"},
    ]
    result = _with_message_cache_breakpoint(msgs)
    assert result[0]["content"] == "first"  # premier inchangé
    assert result[1]["content"] == "ok"  # milieu inchangé
    assert result[2]["content"] == [{"type": "text", "text": "second", "cache_control": {"type": "ephemeral"}}]


def test_empty_list_content_is_left_alone():
    msgs = [{"role": "user", "content": []}]
    result = _with_message_cache_breakpoint(msgs)
    assert result == msgs


def test_non_dict_block_skipped_gracefully():
    """Anthropic ContentBlock objects (pydantic models) are not dicts; we skip them."""

    class FakePydanticBlock:
        type = "text"
        text = "hello"

    msgs = [{"role": "assistant", "content": [FakePydanticBlock()]}]
    result = _with_message_cache_breakpoint(msgs)
    assert result == msgs  # inchangé, pas d'exception
