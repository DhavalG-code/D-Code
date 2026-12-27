from typing import Any

from nightcode.shared.schemas import MessagePart, ReasoningPart, TextPart, ToolPart


def apply_stream_event(parts: list[MessagePart], event: dict[str, Any]) -> None:
    """Fold one SSE content event into `parts`. Used by both the server and the CLI
    so that what gets saved always matches what was displayed."""
    etype = event.get("type")
    last = parts[-1] if parts else None

    if etype == "reasoning-delta":
        # A signature closes a thinking block, so later deltas start a new part.
        if isinstance(last, ReasoningPart) and last.signature is None:
            last.text += event["delta"]
        else:
            parts.append(ReasoningPart(text=event["delta"]))
    elif etype == "reasoning-signature":
        if isinstance(last, ReasoningPart) and last.signature is None:
            last.signature = event["signature"]
        else:
            parts.append(ReasoningPart(text="", signature=event["signature"]))
    elif etype == "text-delta":
        if isinstance(last, TextPart):
            last.text += event["delta"]
        else:
            parts.append(TextPart(text=event["delta"]))
    elif etype == "tool-call":
        parts.append(
            ToolPart(
                tool_call_id=event["tool_call_id"],
                tool_name=event["tool_name"],
                input=event.get("input", {}),
                state="input-available",
            )
        )
