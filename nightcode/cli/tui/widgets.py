from dataclasses import dataclass
from rich.markup import escape
from nightcode.cli.tui.themes import DEFAULT_THEME, Theme
from nightcode.shared.schemas import ChatMessage, MessagePart, Mode, ReasoningPart, TextPart, ToolPart


@dataclass
class PartGroup:
    part_type: str
    parts: list[MessagePart]


def group_consecutive_parts(parts: list[MessagePart]) -> list[PartGroup]:
    groups: list[PartGroup] = []
    for part in parts:
        ptype = f"tool-{part.tool_name}" if isinstance(part, ToolPart) else part.type
        if groups and groups[-1].part_type == ptype:
            groups[-1].parts.append(part)
        else:
            groups.append(PartGroup(part_type=ptype, parts=[part]))
    return groups


def mode_badge(mode: Mode | None, theme: Theme) -> str:
    if mode == Mode.PLAN:
        return f"[{theme.colors.plan_mode}]PLAN[/]"
    return f"[{theme.colors.primary}]BUILD[/]"


def render_message_markup(msg: ChatMessage, theme: Theme = DEFAULT_THEME) -> str:
    colors = theme.colors
    if msg.role == "user":
        text = "".join(p.text for p in msg.parts if isinstance(p, TextPart))
        return f"┃ {mode_badge(msg.metadata.mode, theme)} [bold]{escape(text)}[/bold]"

    lines: list[str] = []
    for group in group_consecutive_parts(msg.parts):
        for part in group.parts:
            if isinstance(part, ReasoningPart):
                if part.text:
                    lines.append(f"[dim]│ [italic {colors.thinking}]Thinking:[/] {escape(part.text)}[/dim]")
            elif isinstance(part, ToolPart):
                args = " ".join(str(v) for v in part.input.values()).replace("\n", " ")
                args = args if len(args) <= 120 else args[:120] + "…"
                suffix = " …" if part.state not in ("output-available", "output-error") else ""
                err = f" [{colors.error}]{escape(part.error_text or '')}[/]" if part.state == "output-error" else ""
                lines.append(f"[dim]│ [{colors.primary}]{escape(part.tool_name)}:[/] {escape(args)}{suffix}{err}[/dim]")
            elif isinstance(part, TextPart):
                lines.append(escape(part.text))

    mode_lbl = "Plan" if msg.metadata.mode == Mode.PLAN else "Build"
    model_lbl = msg.metadata.model or "unknown"
    dur = f" › {msg.metadata.duration_ms / 1000:.1f}s" if msg.metadata.duration_ms is not None else ""
    lines.append(f"[dim]◉ {mode_lbl} › {escape(model_lbl)}{dur}[/dim]")
    return "\n".join(lines)
