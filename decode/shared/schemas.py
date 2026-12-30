from enum import Enum
from typing import Annotated, Any, Literal, Union
from pydantic import BaseModel, Field


class Mode(str, Enum):
    BUILD = "BUILD"
    PLAN = "PLAN"


class ReadFileInput(BaseModel):
    path: str = Field(description="Relative path to the file to read")
    offset: int = Field(default=1, ge=1, description="Line number to start reading from (first line is 1)")
    limit: int | None = Field(default=None, ge=1, description="Maximum number of lines to read")


class ListDirectoryInput(BaseModel):
    path: str = Field(default=".", description="Relative directory path to list")


class GlobInput(BaseModel):
    pattern: str = Field(description="Glob pattern to match files")
    path: str = Field(default=".", description="Directory to search from")


class GrepInput(BaseModel):
    pattern: str = Field(description="Regex pattern to search for")
    path: str = Field(default=".", description="Directory to search from")
    include: str | None = Field(default=None, description="Optional glob for files to include")


class WriteFileInput(BaseModel):
    path: str = Field(description="Relative path to write")
    content: str = Field(description="File contents")


class EditFileInput(BaseModel):
    path: str = Field(description="Relative path to edit")
    old_string: str = Field(min_length=1, description="Exact text to replace; must be unique")
    new_string: str = Field(description="Replacement text")


class BashInput(BaseModel):
    command: str = Field(description="Shell command to run")
    description: str | None = Field(default=None, description="Short description of the command")
    timeout_ms: int | None = Field(default=None, description="Timeout in milliseconds")

class ToolSpec(BaseModel):
    name: str
    description: str
    input_model: type[BaseModel]

    def to_llm_tool(self) -> dict[str, Any]:
        schema = self.input_model.model_json_schema()
        schema.pop("title", None)
        return {
            "type": "function",
            "function": {
                "name": self.name,
                "description": self.description,
                "parameters": schema,
            },
        }

READ_ONLY_TOOLS: dict[str, ToolSpec] = {
    "readFile": ToolSpec(
        name="readFile",
        description=(
            "Read a file from the current project directory. Long files are cut short: "
            "if the result has nextOffset, call again with that offset to read on."
        ),
        input_model=ReadFileInput,
    ),
    "listDirectory": ToolSpec(
        name="listDirectory",
        description="List entries in a directory under the current project directory.",
        input_model=ListDirectoryInput,
    ),
    "glob": ToolSpec(
        name="glob",
        description="Find files matching a glob pattern under the current project directory.",
        input_model=GlobInput,
    ),
    "grep": ToolSpec(
        name="grep",
        description="Search file contents with a regular expression under the current project directory.",
        input_model=GrepInput,
    ),
}

BUILD_TOOLS: dict[str, ToolSpec] = {
    **READ_ONLY_TOOLS,
    "writeFile": ToolSpec(
        name="writeFile",
        description="Create or overwrite a file under the current project directory.",
        input_model=WriteFileInput,
    ),
    "editFile": ToolSpec(
        name="editFile",
        description="Replace exact text in a file under the current project directory.",
        input_model=EditFileInput,
    ),
    "bash": ToolSpec(
        name="bash",
        description="Run a shell command in the current project directory.",
        input_model=BashInput,
    ),
}


def get_tool_contracts(mode: Mode) -> dict[str, ToolSpec]:
    return dict(READ_ONLY_TOOLS if mode == Mode.PLAN else BUILD_TOOLS)


def to_llm_tool_definitions(mode: Mode) -> list[dict[str, Any]]:
    return [spec.to_llm_tool() for spec in get_tool_contracts(mode).values()]

class TextPart(BaseModel):
    type: Literal["text"] = "text"
    text: str


class ReasoningPart(BaseModel):
    type: Literal["reasoning"] = "reasoning"
    text: str
    # Anthropic signs thinking blocks and requires them back unchanged on tool rounds.
    signature: str | None = None


class ToolPart(BaseModel):
    type: Literal["tool"] = "tool"
    tool_call_id: str
    tool_name: str
    input: dict[str, Any] = Field(default_factory=dict)
    state: Literal["input-streaming", "input-available", "output-available", "output-error"] = "input-available"
    output: Any = None
    error_text: str | None = None


MessagePart = Annotated[Union[TextPart, ReasoningPart, ToolPart], Field(discriminator="type")]


class MessageMetadata(BaseModel):
    mode: Mode | None = None
    model: str | None = None
    duration_ms: int | None = None
    input_tokens: int | None = None
    output_tokens: int | None = None


class ChatMessage(BaseModel):
    id: str
    role: Literal["user", "assistant"]
    parts: list[MessagePart]
    metadata: MessageMetadata = Field(default_factory=MessageMetadata)