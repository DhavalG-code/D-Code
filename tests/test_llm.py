from types import SimpleNamespace as NS

import pytest

from decode.server.lib import llm
from decode.shared.models import find_supported_chat_model
from decode.shared.schemas import ChatMessage, MessageMetadata, Mode, ReasoningPart, TextPart, ToolPart
from decode.shared.stream import apply_stream_event

OPUS = "claude-opus-4-6"


def _chunk(content=None, reasoning=None, blocks=None, tools=None, usage=None):
    delta = NS(content=content, reasoning_content=reasoning, thinking_blocks=blocks, tool_calls=tools)
    return NS(choices=[NS(delta=delta)], usage=usage)


def _tool(index, arguments, id=None, name=None):
    return NS(index=index, id=id, function=NS(name=name, arguments=arguments))


async def _run(monkeypatch, chunks):
    async def fake_completion(**_kw):
        async def gen():
            for c in chunks:
                yield c
        return gen()

    monkeypatch.setattr(llm.litellm, "acompletion", fake_completion)
    events = []
    model = find_supported_chat_model(OPUS)
    async for e in llm.stream_llm_turn(model=model, system_prompt="s", messages=[], mode=Mode.BUILD):
        events.append(e)
    return events


async def test_interleaved_tool_fragments_are_reassembled(monkeypatch):
    events = await _run(monkeypatch, [
        _chunk(tools=[_tool(0, '{"pa', "c0", "readFile")]),
        _chunk(tools=[_tool(1, '{"pattern"', "c1", "grep")]),
        _chunk(tools=[_tool(0, 'th": "a.py"}'), _tool(1, ': "x"}')]),
        _chunk(usage=NS(prompt_tokens=5, completion_tokens=2)),
    ])
    calls = [e for e in events if e["type"] == "tool-call"]
    assert [(c["tool_call_id"], c["input"]) for c in calls] == [("c0", {"path": "a.py"}), ("c1", {"pattern": "x"})]


async def test_usage_is_reported_before_malformed_tool_json_fails(monkeypatch):
    seen = []

    async def collect():
        async def fake_completion(**_kw):
            async def gen():
                yield _chunk(tools=[_tool(0, '{"path": "a', "c0", "writeFile")])
                yield _chunk(usage=NS(prompt_tokens=5, completion_tokens=2))
            return gen()

        monkeypatch.setattr(llm.litellm, "acompletion", fake_completion)
        model = find_supported_chat_model(OPUS)
        async for e in llm.stream_llm_turn(model=model, system_prompt="s", messages=[], mode=Mode.BUILD):
            seen.append(e)

    with pytest.raises(ValueError, match="writeFile"):
        await collect()
    assert seen == [{"type": "usage", "input_tokens": 5, "output_tokens": 2}]


async def test_thinking_signature_round_trips_to_the_same_model_only(monkeypatch):
    events = await _run(monkeypatch, [
        _chunk(reasoning="hmm", blocks=[{"type": "thinking", "thinking": "hmm"}]),
        _chunk(blocks=[{"type": "thinking", "thinking": "", "signature": "SIG"}]),
        _chunk(tools=[_tool(0, "{}", "c0", "listDirectory")]),
    ])
    parts = []
    for e in events:
        apply_stream_event(parts, e)
    assert parts[0] == ReasoningPart(text="hmm", signature="SIG")
    parts[1].state, parts[1].output = "output-available", {}

    msg = ChatMessage(id="a", role="assistant", parts=parts, metadata=MessageMetadata(model=OPUS))
    sent = llm.to_litellm_messages("s", [msg], OPUS)[1]
    assert sent["thinking_blocks"] == [{"type": "thinking", "thinking": "hmm", "signature": "SIG"}]
    for other in ("claude-sonnet-4-6", "gpt-5.4"):
        assert "thinking_blocks" not in llm.to_litellm_messages("s", [msg], other)[1]


def test_tool_error_becomes_tool_message():
    part = ToolPart(tool_call_id="c", tool_name="readFile", state="output-error", error_text="nope")
    out = llm.to_litellm_messages("s", [ChatMessage(id="a", role="assistant", parts=[TextPart(text="t"), part])])
    assert out[2] == {"role": "tool", "tool_call_id": "c", "content": '{"error": "nope"}'}


def test_thinking_from_earlier_turns_is_not_replayed():
    def turn(n):
        return [
            ChatMessage(id=f"u{n}", role="user", parts=[TextPart(text="q")]),
            ChatMessage(id=f"a{n}", role="assistant", metadata=MessageMetadata(model="claude-haiku-5-5"), parts=[
                ReasoningPart(text="", signature=f"SIG{n}"),
                ToolPart(tool_call_id=f"c{n}", tool_name="glob", state="output-available", output={}),
            ]),
        ]

    out = llm.to_litellm_messages("s", turn(1) + turn(2), "claude-haiku-5-5")
    assistants = [m for m in out if m["role"] == "assistant"]
    assert "thinking_blocks" not in assistants[0]
    assert assistants[1]["thinking_blocks"] == [{"type": "thinking", "thinking": "", "signature": "SIG2"}]


def test_blank_reply_from_a_stopped_turn_is_not_sent():
    out = llm.to_litellm_messages("s", [ChatMessage(id="a", role="assistant", parts=[TextPart(text="\n\n")])])
    assert [m["role"] for m in out] == ["system"]
