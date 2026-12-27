from dataclasses import dataclass
import os
from pathlib import Path
import re

MENTION_CHAR_RE = re.compile(r"[A-Za-z0-9._/-]")
IGNORED_DIRS = {".git", "node_modules", ".venv", "__pycache__", ".pytest_cache"}
MAX_FALLBACK_CANDIDATES = 32


@dataclass(frozen=True)
class MentionMatch:
    start: int
    end: int
    query: str


@dataclass(frozen=True)
class MentionCandidate:
    path: str
    kind: str  # "file" | "directory"


def find_active_mention(text: str, cursor_offset: int) -> MentionMatch | None:
    safe = max(0, min(cursor_offset, len(text)))
    start = safe
    while start > 0 and not text[start - 1].isspace():
        start -= 1
    end = safe
    while end < len(text) and not text[end].isspace():
        end += 1

    token = text[start:end]
    rel_cursor = safe - start
    mention_start = token.rfind("@", 0, rel_cursor + 1)
    if mention_start == -1:
        return None
    if mention_start > 0 and MENTION_CHAR_RE.match(token[mention_start - 1]):
        return None

    mention_end = mention_start + 1
    while mention_end < len(token) and MENTION_CHAR_RE.match(token[mention_end]):
        mention_end += 1
    if not (mention_start <= rel_cursor <= mention_end):
        return None

    return MentionMatch(
        start=start + mention_start,
        end=start + mention_end,
        query=token[mention_start + 1 : mention_end],
    )


def get_mention_candidates(query: str, cwd: Path | None = None) -> list[MentionCandidate]:
    root = (cwd or Path.cwd()).resolve()
    norm = query[2:] if query.startswith("./") else query
    if norm.startswith("/"):
        return []

    if norm.endswith("/"):
        dir_part, name_prefix = norm[:-1], ""
    elif "/" in norm:
        dir_part, name_prefix = norm.rsplit("/", 1)
    else:
        dir_part, name_prefix = "", norm

    target_dir = (root / (dir_part or ".")).resolve()
    if not target_dir.is_relative_to(root) or not target_dir.is_dir():
        return []

    lower_prefix = name_prefix.lower()
    show_hidden = name_prefix.startswith(".")

    direct: list[MentionCandidate] = []
    for entry in target_dir.iterdir():
        if not show_hidden and entry.name.startswith("."):
            continue
        if lower_prefix and not entry.name.lower().startswith(lower_prefix):
            continue
        kind = "directory" if entry.is_dir() else "file"
        rel = f"{dir_part}/{entry.name}" if dir_part else entry.name
        direct.append(MentionCandidate(path=f"{rel}/" if kind == "directory" else rel, kind=kind))

    direct.sort(key=lambda c: (0 if c.kind == "directory" else 1, c.path.lower()))
    if direct or dir_part != "" or name_prefix == "":
        return direct

    fallback: list[MentionCandidate] = []
    for current, dirs, files in os.walk(root):
        # Prune in place so we never descend into .venv, node_modules, etc.
        dirs[:] = [d for d in dirs if d not in IGNORED_DIRS and (show_hidden or not d.startswith("."))]
        rel_dir = Path(current).relative_to(root)
        for name in [*dirs, *files]:
            if not name.lower().startswith(lower_prefix) or (not show_hidden and name.startswith(".")):
                continue
            kind = "directory" if name in dirs else "file"
            s = (rel_dir / name).as_posix()
            fallback.append(MentionCandidate(path=f"{s}/" if kind == "directory" else s, kind=kind))
        if len(fallback) >= MAX_FALLBACK_CANDIDATES:
            del fallback[MAX_FALLBACK_CANDIDATES:]
            break

    fallback.sort(key=lambda c: c.path.lower())
    return fallback
