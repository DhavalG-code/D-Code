import asyncio
import fnmatch
import os
import re
import signal
import subprocess
from pathlib import Path
from typing import Any

from nightcode.shared.schemas import (
    BashInput, EditFileInput, GlobInput, GrepInput,
    ListDirectoryInput, Mode, READ_ONLY_TOOLS, ReadFileInput, WriteFileInput,
)

MAX_FILE_SIZE = 10_000
MAX_RESULTS = 200
MAX_MATCHES = 50
MAX_OUTPUT = 20_000
DEFAULT_TIMEOUT_MS = 30_000
IGNORED_DIRS = {".git", "node_modules", ".venv", "__pycache__", ".pytest_cache"}

def resolve_inside_cwd(path: str, cwd: Path | None = None) -> tuple[Path, Path]:
    root = (cwd or Path.cwd()).resolve()
    target = (root / path).resolve()
    if not target.is_relative_to(root):
        raise PermissionError("Path is outside the project directory")
    return root, target


def truncate(value: str, limit: int) -> str:
    if len(value) <= limit:
        return value
    return f"{value[:limit]}\n... (truncated, {len(value)} total chars)"


def _should_skip(rel_parts: tuple[str, ...]) -> bool:
    return any(part in IGNORED_DIRS or part.startswith(".") for part in rel_parts)

async def _kill_process_tree(proc: asyncio.subprocess.Process) -> None:
    """proc.kill() only kills the shell; the command it started would keep running."""
    if proc.returncode is not None:
        return
    if os.name == "nt":
        killer = await asyncio.create_subprocess_exec(
            "taskkill", "/T", "/F", "/PID", str(proc.pid),
            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
        )
        await killer.wait()
    else:
        try:
            os.killpg(proc.pid, signal.SIGKILL)
        except ProcessLookupError:
            pass
    await proc.wait()


async def execute_local_tool(
    tool_name: str,
    raw_input: dict[str, Any],
    mode: Mode,
    cwd: Path | None = None,
) -> dict[str, Any]:
    if mode == Mode.PLAN and tool_name not in READ_ONLY_TOOLS:
        raise PermissionError(f"Tool {tool_name} is not available in PLAN mode")

    if tool_name == "readFile":
        args = ReadFileInput.model_validate(raw_input)
        _, resolved = resolve_inside_cwd(args.path, cwd)
        content = resolved.read_text(encoding="utf-8")
        if len(content) > MAX_FILE_SIZE:
            return {"content": content[:MAX_FILE_SIZE], "truncated": True, "totalLength": len(content)}
        return {"content": content}

    if tool_name == "listDirectory":
        args = ListDirectoryInput.model_validate(raw_input)
        root, resolved = resolve_inside_cwd(args.path, cwd)
        entries = [
            {"name": e.name, "type": "directory" if e.is_dir() else "file"}
            for e in resolved.iterdir()
            if not e.name.startswith(".") and e.name not in IGNORED_DIRS
        ]
        entries.sort(key=lambda e: (0 if e["type"] == "directory" else 1, e["name"].lower()))
        rel = resolved.relative_to(root).as_posix()
        return {"path": "." if rel in ("", ".") else rel, "entries": entries}
    
    if tool_name == "glob":
        args = GlobInput.model_validate(raw_input)
        root, resolved = resolve_inside_cwd(args.path, cwd)
        files: list[str] = []
        truncated = False
        for match in resolved.glob(args.pattern):
            if not match.is_file():
                continue
            rel = match.relative_to(root)
            if _should_skip(rel.parts):
                continue
            if len(files) >= MAX_RESULTS:
                truncated = True
                break
            files.append(rel.as_posix())
        files.sort()
        return {"files": files, **({"truncated": True} if truncated else {})}

    if tool_name == "grep":
        args = GrepInput.model_validate(raw_input)
        root, resolved = resolve_inside_cwd(args.path, cwd)
        regex = re.compile(args.pattern)
        matches: list[dict[str, Any]] = []
        total_matches = 0
        for fp in resolved.rglob("*"):
            if not fp.is_file():
                continue
            rel = fp.relative_to(root)
            if _should_skip(rel.parts):
                continue
            if args.include and not fnmatch.fnmatch(fp.name, args.include):
                continue
            try:
                text = fp.read_text(encoding="utf-8", errors="ignore")
            except OSError:
                continue
            for line_no, line in enumerate(text.splitlines(), start=1):
                if regex.search(line):
                    total_matches += 1
                    if len(matches) < MAX_MATCHES:
                        matches.append({"file": rel.as_posix(), "line": line_no, "content": line})
        if not matches:
            return {"matches": [], "message": "No matches found"}
        return {"matches": matches, **({"truncated": True, "totalMatches": total_matches} if total_matches > MAX_MATCHES else {})}

    if tool_name == "writeFile":
        args = WriteFileInput.model_validate(raw_input)
        root, resolved = resolve_inside_cwd(args.path, cwd)
        resolved.parent.mkdir(parents=True, exist_ok=True)
        resolved.write_text(args.content, encoding="utf-8")
        return {
            "success": True,
            "path": resolved.relative_to(root).as_posix(),
            "bytesWritten": len(args.content.encode("utf-8")),
        }

    if tool_name == "editFile":
        args = EditFileInput.model_validate(raw_input)
        root, resolved = resolve_inside_cwd(args.path, cwd)
        content = resolved.read_text(encoding="utf-8")
        occurrences = content.count(args.old_string)
        if occurrences == 0:
            raise ValueError("old_string not found in file")
        if occurrences > 1:
            raise ValueError(f"old_string is ambiguous; found {occurrences} matches")
        resolved.write_text(content.replace(args.old_string, args.new_string, 1), encoding="utf-8")
        return {"success": True, "path": resolved.relative_to(root).as_posix()}        

    if tool_name == "bash":
        args = BashInput.model_validate(raw_input)
        root, _ = resolve_inside_cwd(".", cwd)
        timeout_sec = (args.timeout_ms or DEFAULT_TIMEOUT_MS) / 1000.0
        proc = await asyncio.create_subprocess_shell(
            args.command,
            cwd=str(root),
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
            env={**os.environ, "TERM": "dumb"},
            start_new_session=os.name != "nt",
        )
        try:
            stdout_b, stderr_b = await asyncio.wait_for(proc.communicate(), timeout=timeout_sec)
        except asyncio.TimeoutError:
            await _kill_process_tree(proc)
            return {
                "stdout": "",
                "stderr": f"Command timed out after {int(timeout_sec * 1000)}ms",
                "exitCode": -1,
            }
        except asyncio.CancelledError:
            await asyncio.shield(_kill_process_tree(proc))
            raise
        return {
            "stdout": truncate(stdout_b.decode("utf-8", errors="replace"), MAX_OUTPUT),
            "stderr": truncate(stderr_b.decode("utf-8", errors="replace"), MAX_OUTPUT),
            "exitCode": proc.returncode,
        }

    raise ValueError(f"Unknown tool: {tool_name}")        