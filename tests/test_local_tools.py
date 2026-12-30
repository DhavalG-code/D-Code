import asyncio
import sys
import pytest
from decode.cli.local_tools import MAX_FILE_SIZE, execute_local_tool
from decode.shared.schemas import Mode


async def test_path_sandbox_blocks_traversal_and_prefix_collision(tmp_path):
    app_dir = tmp_path / "app"
    secret_dir = tmp_path / "app-secrets"
    app_dir.mkdir()
    secret_dir.mkdir()
    (secret_dir / ".env").write_text("SECRET=123", encoding="utf-8")

    with pytest.raises(PermissionError):
        await execute_local_tool("readFile", {"path": "../app-secrets/.env"}, Mode.BUILD, cwd=app_dir)


async def test_plan_mode_blocks_mutating_tools(tmp_path):
    for tool_name, payload in [
        ("writeFile", {"path": "x.txt", "content": "hi"}),
        ("editFile", {"path": "x.txt", "old_string": "a", "new_string": "b"}),
        ("bash", {"command": "echo hi"}),
    ]:
        with pytest.raises(PermissionError):
            await execute_local_tool(tool_name, payload, Mode.PLAN, cwd=tmp_path)


async def test_read_write_list_glob_grep(tmp_path):
    res_w = await execute_local_tool("writeFile", {"path": "src/demo.py", "content": "port = 3000\n"}, Mode.BUILD, cwd=tmp_path)
    assert res_w["success"] is True

    res_l = await execute_local_tool("listDirectory", {"path": "."}, Mode.PLAN, cwd=tmp_path)
    assert res_l["entries"] == [{"name": "src", "type": "directory"}]

    res_gl = await execute_local_tool("glob", {"pattern": "**/*.py"}, Mode.PLAN, cwd=tmp_path)
    assert res_gl["files"] == ["src/demo.py"]

    res_gr = await execute_local_tool("grep", {"pattern": "3000", "include": "*.py"}, Mode.PLAN, cwd=tmp_path)
    assert res_gr["matches"][0]["file"] == "src/demo.py"

    big = "x" * (MAX_FILE_SIZE + 500)
    (tmp_path / "big.txt").write_text(big, encoding="utf-8")
    res_r = await execute_local_tool("readFile", {"path": "big.txt"}, Mode.PLAN, cwd=tmp_path)
    assert res_r["truncated"] is True
    assert len(res_r["content"]) == MAX_FILE_SIZE


async def test_edit_file_requires_unique_match(tmp_path):
    f = tmp_path / "srv.py"
    f.write_text("port = 3000\nport = 3000\n", encoding="utf-8")

    with pytest.raises(ValueError, match="ambiguous"):
        await execute_local_tool("editFile", {"path": "srv.py", "old_string": "port = 3000", "new_string": "port = 8000"}, Mode.BUILD, cwd=tmp_path)

    with pytest.raises(ValueError, match="not found"):
        await execute_local_tool("editFile", {"path": "srv.py", "old_string": "port = 9999", "new_string": "x"}, Mode.BUILD, cwd=tmp_path)

    f.write_text("host = 'localhost'\nport = 3000\n", encoding="utf-8")
    res = await execute_local_tool("editFile", {"path": "srv.py", "old_string": "port = 3000", "new_string": "port = 8080"}, Mode.BUILD, cwd=tmp_path)
    assert res["success"] is True
    assert "port = 8080" in f.read_text(encoding="utf-8")


async def test_bash_timeout_kills_hanging_command(tmp_path):
    cmd = f'"{sys.executable}" -c "import time; time.sleep(5)"'
    res = await execute_local_tool("bash", {"command": cmd, "timeout_ms": 200}, Mode.BUILD, cwd=tmp_path)
    assert res["exitCode"] == -1
    assert "timed out" in res["stderr"].lower()


async def test_cancelled_bash_kills_the_whole_process_tree(tmp_path):
    (tmp_path / "child.py").write_text(
        "import pathlib, time\npathlib.Path('started').touch()\ntime.sleep(3)\npathlib.Path('survived').touch()\n",
        encoding="utf-8",
    )
    task = asyncio.create_task(
        execute_local_tool("bash", {"command": f'"{sys.executable}" child.py'}, Mode.BUILD, cwd=tmp_path)
    )
    while not (tmp_path / "started").exists():
        await asyncio.sleep(0.05)
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    await asyncio.sleep(3.5)
    assert not (tmp_path / "survived").exists()


@pytest.mark.parametrize("newline", ["\n", "\r\n"])
async def test_edits_and_overwrites_keep_the_files_line_endings(tmp_path, newline):
    f = tmp_path / "a.txt"
    f.write_bytes(newline.join(["one", "two", "three", ""]).encode())

    edit = {"path": "a.txt", "old_string": "one\ntwo", "new_string": "1\n2"}
    await execute_local_tool("editFile", edit, Mode.BUILD, cwd=tmp_path)
    assert f.read_bytes() == newline.join(["1", "2", "three", ""]).encode()

    await execute_local_tool("writeFile", {"path": "a.txt", "content": "x\ny\n"}, Mode.BUILD, cwd=tmp_path)
    assert f.read_bytes() == newline.join(["x", "y", ""]).encode()


async def test_edit_leaves_other_lines_alone_when_endings_are_mixed(tmp_path):
    f = tmp_path / "mixed.txt"
    f.write_bytes(b"a\nb\r\nc\n")
    await execute_local_tool("editFile", {"path": "mixed.txt", "old_string": "c", "new_string": "C"}, Mode.BUILD, cwd=tmp_path)
    assert f.read_bytes() == b"a\nb\r\nC\n"


async def test_long_file_can_be_read_to_the_end_in_pieces(tmp_path):
    text = "".join(f"line {n}\n" for n in range(1, 3001))
    (tmp_path / "long.txt").write_text(text, encoding="utf-8")

    pieces, offset = [], 1
    while offset:
        res = await execute_local_tool("readFile", {"path": "long.txt", "offset": offset}, Mode.PLAN, cwd=tmp_path)
        assert len(res["content"]) <= MAX_FILE_SIZE
        pieces.append(res["content"])
        offset = res.get("nextOffset")
    assert len(pieces) > 1 and "".join(pieces) == text

    res = await execute_local_tool("readFile", {"path": "long.txt", "offset": 10, "limit": 2}, Mode.PLAN, cwd=tmp_path)
    assert res["content"] == "line 10\nline 11\n" and res["nextOffset"] == 12

    with pytest.raises(ValueError, match="past the end"):
        await execute_local_tool("readFile", {"path": "long.txt", "offset": 3001}, Mode.PLAN, cwd=tmp_path)


async def test_empty_file_and_overlong_line_can_be_read(tmp_path):
    (tmp_path / "empty.txt").touch()
    assert await execute_local_tool("readFile", {"path": "empty.txt"}, Mode.PLAN, cwd=tmp_path) == {"content": ""}

    (tmp_path / "min.js").write_text("x" * (MAX_FILE_SIZE + 1) + "\nend\n", encoding="utf-8")
    res = await execute_local_tool("readFile", {"path": "min.js"}, Mode.PLAN, cwd=tmp_path)
    assert res["nextOffset"] == 2 and "too long" in res["message"]


@pytest.mark.parametrize("name", [".env", ".ENV", ".env.local", "server.pem", "id_ed25519"])
async def test_secret_files_are_not_read_or_searched(tmp_path, name):
    (tmp_path / name).write_text("TOKEN=abc", encoding="utf-8")
    for mode in Mode:
        with pytest.raises(PermissionError, match="secrets"):
            await execute_local_tool("readFile", {"path": name}, mode, cwd=tmp_path)
    assert (await execute_local_tool("grep", {"pattern": "TOKEN"}, Mode.PLAN, cwd=tmp_path))["matches"] == []


@pytest.mark.skipif(sys.platform != "win32", reason="Windows file name aliases")
@pytest.mark.parametrize("alias", [".env.", ".env::$DATA", ".env "])
async def test_windows_aliases_do_not_expose_secret_files(tmp_path, alias):
    (tmp_path / ".env").write_text("TOKEN=abc", encoding="utf-8")
    with pytest.raises((PermissionError, OSError)):
        await execute_local_tool("readFile", {"path": alias}, Mode.PLAN, cwd=tmp_path)


async def test_example_env_file_can_be_read(tmp_path):
    (tmp_path / ".env.example").write_text("TOKEN=", encoding="utf-8")
    assert (await execute_local_tool("readFile", {"path": ".env.example"}, Mode.PLAN, cwd=tmp_path))["content"] == "TOKEN="
