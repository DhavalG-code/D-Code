import asyncio
import difflib
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from enum import Enum
from pathlib import Path
from typing import Any

from decode.cli.local_tools import apply_edit, read_raw, resolve_inside_cwd
from decode.shared.schemas import BUILD_TOOLS, READ_ONLY_TOOLS, BashInput, EditFileInput, WriteFileInput

MUTATING_TOOLS = frozenset(BUILD_TOOLS) - frozenset(READ_ONLY_TOOLS)


class Decision(str, Enum):
    ONCE = "once"
    ALWAYS = "always"
    DENY = "deny"


class ApprovalDenied(Exception):
    """The user said no to a tool call."""


@dataclass(frozen=True)
class ApprovalRequest:
    title: str
    preview: str


def make_diff(path: str, old: str, new: str) -> str:
    lines = difflib.unified_diff(old.splitlines(), new.splitlines(), fromfile=path, tofile=path, lineterm="")
    return "\n".join(lines)


def approval_key(tool_name: str, raw_input: dict[str, Any]) -> tuple[str, ...]:
    """What "always allow" covers: one exact command, or every use of a file tool."""
    if tool_name == "bash":
        return (tool_name, raw_input["command"])
    return (tool_name,)


def build_request(tool_name: str, raw_input: dict[str, Any], cwd: Path | None = None) -> ApprovalRequest:
    if tool_name == "bash":
        args = BashInput.model_validate(raw_input)
        title = f"Run command: {args.description}" if args.description else "Run command"
        return ApprovalRequest(title=title, preview=args.command)

    if tool_name == "writeFile":
        args = WriteFileInput.model_validate(raw_input)
        _, target = resolve_inside_cwd(args.path, cwd)
        old = read_raw(target) if target.exists() else ""
        return ApprovalRequest(title=f"Write {args.path}", preview=make_diff(args.path, old, args.content))

    if tool_name == "editFile":
        args = EditFileInput.model_validate(raw_input)
        _, target = resolve_inside_cwd(args.path, cwd)
        old = read_raw(target)
        new = apply_edit(old, args.old_string, args.new_string)
        return ApprovalRequest(title=f"Edit {args.path}", preview=make_diff(args.path, old, new))

    raise ValueError(f"Unknown mutating tool: {tool_name}")


Ask = Callable[[ApprovalRequest], Awaitable[Decision]]


class ApprovalGate:
    def __init__(self, ask: Ask) -> None:
        self._ask = ask
        self._always: set[tuple[str, ...]] = set()
        self._lock = asyncio.Lock()

    async def run(
        self,
        tool_name: str,
        raw_input: dict[str, Any],
        execute: Callable[[], Awaitable[Any]],
        cwd: Path | None = None,
    ) -> Any:
        if tool_name not in MUTATING_TOOLS:
            return await execute()

        # Held while the tool runs too, so the next preview is built from up-to-date files.
        async with self._lock:
            request = build_request(tool_name, raw_input, cwd)
            key = approval_key(tool_name, raw_input)
            if key not in self._always:
                decision = await self._ask(request)
                if decision == Decision.DENY:
                    raise ApprovalDenied("The user denied this. Ask them what to do instead of trying another way.")
                if decision == Decision.ALWAYS:
                    self._always.add(key)
            return await execute()