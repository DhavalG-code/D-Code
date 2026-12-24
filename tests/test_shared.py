import pytest
from pydantic import ValidationError
from nightcode.shared.models import DEFAULT_CHAT_MODEL_ID, find_supported_chat_model
from nightcode.shared.schemas import (
    ChatMessage, EditFileInput, Mode, ReasoningPart, TextPart, ToolPart,
    get_tool_contracts, to_llm_tool_definitions,
)


def test_plan_mode_excludes_mutating_tools_and_returns_copy():
    plan = get_tool_contracts(Mode.PLAN)
    assert set(plan.keys()) == {"readFile", "listDirectory", "glob", "grep"}
    plan["hacked"] = plan["readFile"]
    assert "hacked" not in get_tool_contracts(Mode.PLAN)


def test_build_mode_generates_7_valid_llm_tool_schemas():
    defs = to_llm_tool_definitions(Mode.BUILD)
    assert len(defs) == 7
    names = {d["function"]["name"] for d in defs}
    assert {"readFile", "writeFile", "editFile", "bash"}.issubset(names)
    assert "title" not in defs[0]["function"]["parameters"]


def test_empty_edit_old_string_is_rejected():
    with pytest.raises(ValidationError):
        EditFileInput(path="a.py", old_string="", new_string="x")


def test_multipart_message_json_roundtrip_and_model_lookup():
    msg = ChatMessage(
        id="m1",
        role="assistant",
        parts=[
            ReasoningPart(text="thinking first"),
            ToolPart(tool_call_id="c1", tool_name="readFile", input={"path": "a.py"}, state="output-available", output={"content": "hi"}),
            TextPart(text="all done"),
        ],
    )
    restored = ChatMessage.model_validate_json(msg.model_dump_json())
    assert isinstance(restored.parts[0], ReasoningPart)
    assert isinstance(restored.parts[1], ToolPart)
    assert isinstance(restored.parts[2], TextPart)
    assert find_supported_chat_model(DEFAULT_CHAT_MODEL_ID) is not None
    assert find_supported_chat_model("nonexistent-model") is None


def test_plan_mode_string_value_excludes_mutating_tools():
    plan = get_tool_contracts("PLAN")
    assert set(plan.keys()) == {"readFile", "listDirectory", "glob", "grep"}