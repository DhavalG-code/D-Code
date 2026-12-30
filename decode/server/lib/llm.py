import json
from collections.abc import AsyncIterator
from typing import Any
import litellm

from decode.shared.models import SupportedChatModel
from decode.shared.schemas import ChatMessage, Mode, ReasoningPart, TextPart, ToolPart, to_llm_tool_definitions

# max_tokens covers thinking + output; LiteLLM's default leaves only ~4k for the answer.
PROVIDER_THINKING_OPTIONS: dict[str, dict[str, Any]] = {
    "claude-opus-4-6": {"thinking": {"type": "enabled", "budget_tokens": 10000}, "max_tokens": 32000},
    "claude-sonnet-4-6": {"thinking": {"type": "enabled", "budget_tokens": 10000}, "max_tokens": 32000},
    # Newer Claude models reject budget_tokens and hide thinking text unless asked for a summary.
    "claude-haiku-5-5": {"thinking": {"type": "adaptive", "display": "summarized"}, "max_tokens": 32000},
    "gpt-5.4": {"reasoning_effort": "medium"},
}

def to_litellm_messages(
    system_prompt: str, messages: list[ChatMessage], model_id: str | None = None
) -> list[dict[str, Any]]:
    uses_thinking = "thinking" in PROVIDER_THINKING_OPTIONS.get(model_id or "", {})
    out: list[dict[str, Any]] = [{"role": "system", "content": system_prompt}]
    last_user = max((i for i, m in enumerate(messages) if m.role == "user"), default=-1)
    for i, msg in enumerate(messages):
        text = "".join(p.text for p in msg.parts if isinstance(p, TextPart))
        if msg.role == "user":
            out.append({"role": "user", "content": text})
            continue

        tool_parts = [p for p in msg.parts if isinstance(p, ToolPart)]
        if not text.strip():
            text = ""  # Claude rejects blank text, which a stopped reply can leave behind
        if not text and not tool_parts:
            continue  # nothing a provider would accept (e.g. reasoning only)
        entry: dict[str, Any] = {"role": "assistant", "content": text or None}
        if tool_parts:
            entry["tool_calls"] = [
                {
                    "id": tp.tool_call_id,
                    "type": "function",
                    "function": {"name": tp.tool_name, "arguments": json.dumps(tp.input)},
                }
                for tp in tool_parts
            ]
        # Thinking is only needed within the current tool loop, and signatures are tied to the
        # model, system prompt and tools, so older ones break after a PLAN/BUILD or model switch.
        if uses_thinking and i > last_user and msg.metadata.model == model_id:
            thinking_blocks = [
                {"type": "thinking", "thinking": p.text, "signature": p.signature}
                for p in msg.parts
                if isinstance(p, ReasoningPart) and p.signature
            ]
            if thinking_blocks:
                entry["thinking_blocks"] = thinking_blocks
        out.append(entry)

        for tp in tool_parts:
            if tp.state in ("output-available", "output-error"):
                payload = tp.output if tp.state == "output-available" else {"error": tp.error_text}
                out.append(
                    {
                        "role": "tool",
                        "tool_call_id": tp.tool_call_id,
                        "content": json.dumps(payload),
                    }
                )
    return out

async def stream_llm_turn(
    *,
    model: SupportedChatModel,
    system_prompt: str,
    messages: list[ChatMessage],
    mode: Mode,
) -> AsyncIterator[dict[str, Any]]:
    response = await litellm.acompletion(
        model=model.litellm_model,
        messages=to_litellm_messages(system_prompt, messages, model.id),
        tools=to_llm_tool_definitions(mode),
        stream=True,
        stream_options={"include_usage": True},
        **PROVIDER_THINKING_OPTIONS.get(model.id, {}),
    )

    tool_buffers: dict[int, dict[str, str]] = {}
    usage = {"input_tokens": 0, "output_tokens": 0}

    async for chunk in response:
        if getattr(chunk, "usage", None):
            usage["input_tokens"] = getattr(chunk.usage, "prompt_tokens", 0) or 0
            usage["output_tokens"] = getattr(chunk.usage, "completion_tokens", 0) or 0

        if not chunk.choices:
            continue
        delta = chunk.choices[0].delta

        reasoning = getattr(delta, "reasoning_content", None)
        if reasoning:
            yield {"type": "reasoning-delta", "delta": reasoning}

        for block in getattr(delta, "thinking_blocks", None) or []:
            if block.get("signature"):
                yield {"type": "reasoning-signature", "signature": block["signature"]}

        if delta.content:
            yield {"type": "text-delta", "delta": delta.content}

        if delta.tool_calls:
            for tc in delta.tool_calls:
                buf = tool_buffers.setdefault(tc.index, {"id": "", "name": "", "arguments": ""})
                if tc.id:
                    buf["id"] = tc.id
                if tc.function and tc.function.name:
                    buf["name"] += tc.function.name
                if tc.function and tc.function.arguments:
                    buf["arguments"] += tc.function.arguments

    # Usage goes first so the turn is still billed if the tool JSON below is malformed.
    yield {"type": "usage", **usage}

    for idx in sorted(tool_buffers):
        buf = tool_buffers[idx]
        try:
            tool_input = json.loads(buf["arguments"] or "{}")
        except json.JSONDecodeError as exc:
            raise ValueError(f"Model returned incomplete arguments for {buf['name']}") from exc
        yield {
            "type": "tool-call",
            "tool_call_id": buf["id"],
            "tool_name": buf["name"],
            "input": tool_input,
        }
