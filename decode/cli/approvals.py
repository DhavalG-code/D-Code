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