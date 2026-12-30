<div align="center">

# Decode

**An AI coding agent that lives in your terminal.**

It reads your code, edits files, runs commands and checks its own work, using Claude, GPT or open models on Groq.

![Python 3.12+](https://img.shields.io/badge/python-3.12%2B-3776AB?logo=python&logoColor=white)
![FastAPI](https://img.shields.io/badge/server-FastAPI-009688?logo=fastapi&logoColor=white)
![Textual](https://img.shields.io/badge/UI-Textual-56D6C2)
![PostgreSQL or SQLite](https://img.shields.io/badge/database-PostgreSQL%20%7C%20SQLite-4169E1?logo=postgresql&logoColor=white)

[Quick start](#quick-start) · [Usage](#usage) · [Configuration](#configuration) · [Architecture](#architecture) · [Security](#security) · [Troubleshooting](#troubleshooting)

![Decode finds a failing test, fixes the code and re-runs the tests](assets/demo.gif)

[Watch in full quality (MP4)](assets/demo.mp4)

</div>

> The recordings show the real app editing and testing real files. The model's replies were scripted, so your results and timings will differ.

## Features

- **Works on your files.** Seven built-in tools read, search, edit and run code in the current project.
- **PLAN and BUILD modes.** PLAN is read-only. BUILD can change files and run commands, prompting for approval (with a diff or command preview) before any edit or shell command. Press `Tab` to switch.
- **Fixes its own mistakes.** Tool errors go back to the model, which can try again for up to 15 rounds per prompt.
- **Streams live.** Text, reasoning and tool calls appear as they happen. Press `Esc` to stop.
- **Your choice of model.** Switch between Anthropic, OpenAI and Groq models mid-conversation.
- **Saved sessions.** Close the terminal and pick up a conversation later.
- **Usage tracking.** Every model call is charged to a credit ledger, based on tokens used.

## Tour

![Changing theme and model, asking a question in PLAN mode, and browsing sessions](assets/tour.gif)

[Watch in full quality (MP4)](assets/tour.mp4)

| | |
|---|---|
| **Plan before you build**<br>![A read-only answer in PLAN mode](assets/plan.png) | **Follow every step**<br>![Reasoning, edits and test runs in BUILD mode](assets/chat.png) |
| **Switch models**<br>![The model picker](assets/models.png) | **Return to past sessions**<br>![The session picker](assets/sessions.png) |
| **Mention files with `@`**<br>![File completion](assets/mention.png) | **Run commands with `/`**<br>![The command menu](assets/commands.png) |

## Quick start

You need [uv](https://docs.astral.sh/uv/) and an API key from [Anthropic](https://platform.claude.com), [OpenAI](https://platform.openai.com) or [Groq](https://console.groq.com/keys).

**1. Install**

```bash
git clone https://github.com/DhavalG-code/D-Code.git
cd D-Code
uv sync
```

**2. Configure**

```bash
cp .env.example .env
```

In `.env`, add at least one API key and set `JWT_SECRET` to a long random value. This prints one:

```bash
uv run python -c "import secrets; print(secrets.token_urlsafe(48))"
```

**3. Start the server**

```bash
uv run uvicorn decode.server.app:app --port 3000
```

**4. Start Decode** in a second terminal. Activate the virtual environment, then go to the project you want to work on:

```powershell
# Windows
.venv\Scripts\Activate.ps1
cd C:\path\to\your\project
decode
```

```bash
# macOS and Linux
source .venv/bin/activate
cd /path/to/your/project
decode
```

**5. Sign in.** Run `/login`, approve in the browser, then run `/upgrade` to add 1,000 free local credits.

The default model needs an Anthropic key. If you use another provider, pick one of its models with `/models` first.

## Usage

Type a request and press `Enter`. For example:

```text
Fix the failing test in @calc.py
```

### Keys

| Key | Action |
|---|---|
| `Tab` | Switch between PLAN and BUILD, or accept the highlighted suggestion |
| `Up` / `Down` | Move through suggestions |
| `Esc` | Close a menu, or stop the current reply |
| `Ctrl+C` | Close a menu, then clear the prompt, then quit |

### Commands

| Command | Action |
|---|---|
| `/new` | Start a new conversation |
| `/sessions` | Open a past conversation |
| `/agents` | Switch between PLAN and BUILD |
| `/models` | Choose a model |
| `/theme` | Choose one of six colour themes |
| `/login`, `/logout` | Sign in or out |
| `/upgrade` | Add credits |
| `/usage` | Show your credit balance |
| `/exit` | Quit |

### Tools

| Tool | PLAN | BUILD | What it does |
|---|:-:|:-:|---|
| `readFile` | ✓ | ✓ | Read a file, up to 10,000 characters at a time |
| `listDirectory` | ✓ | ✓ | List a folder |
| `glob` | ✓ | ✓ | Find files by name |
| `grep` | ✓ | ✓ | Search file contents |
| `writeFile` | | ✓ | Create or overwrite a file |
| `editFile` | | ✓ | Replace one exact piece of text |
| `bash` | | ✓ | Run a shell command (30-second default timeout) |

### Models

| Provider | Models | Key |
|---|---|---|
| Anthropic | `claude-opus-4-6` (default), `claude-sonnet-4-6`, `claude-haiku-4-5`, `claude-haiku-5-5` | `ANTHROPIC_API_KEY` |
| OpenAI | `gpt-5.4`, `gpt-5.4-mini`, `gpt-5.4-nano` | `OPENAI_API_KEY` |
| Groq | `gpt-oss-20b`, `gpt-oss-120b` (for simple testing) | `GROQ_API_KEY` |

To add a model or change the default, edit [`decode/shared/models.py`](decode/shared/models.py).

## Configuration

Settings are read from `.env`. Restart the server after changing them.

| Variable | Default | Purpose |
|---|---|---|
| `API_URL` | `http://localhost:3000` | Where the client finds the server |
| `DATABASE_URL` | `sqlite+aiosqlite:///./decode.db` | Database connection |
| `JWT_SECRET` | An insecure development value | Signs login tokens. Always set your own |
| `ANTHROPIC_API_KEY` | None | Claude models |
| `OPENAI_API_KEY` | None | GPT models |
| `GROQ_API_KEY` | None | Groq models |

### PostgreSQL

SQLite needs no setup. To use PostgreSQL, connect as an admin (`psql -U postgres`) and run:

```sql
CREATE USER decode WITH PASSWORD 'YOUR_PASSWORD';
CREATE DATABASE decode OWNER decode;
```

Then set this in `.env`:

```bash
DATABASE_URL=postgresql+asyncpg://decode:YOUR_PASSWORD@localhost:5432/decode
```

Keep `+asyncpg`, and URL-encode symbols in the password (`@` becomes `%40`). Tables are created when the server starts. Existing SQLite data is not copied.

## Architecture

The server holds the API keys, sessions and billing. The client holds your files. The model never touches your disk directly: it asks for a tool, the client runs it locally, and the result goes back.

```mermaid
sequenceDiagram
    actor You
    participant CLI as Decode client
    participant API as FastAPI server
    participant LLM as Model provider

    You->>CLI: Fix the failing test
    CLI->>API: POST /chat
    API->>LLM: Conversation and tool list
    LLM-->>API: Tool call (readFile)
    API-->>CLI: Streamed events
    Note over CLI: Runs the tool on your machine
    CLI->>API: POST /chat with the result
    API->>LLM: Continue
    LLM-->>API: Final answer
    API-->>CLI: Streamed text
    Note over API: Saves the turn
```

Each model call is billed as it finishes. A turn is saved once no tool calls are waiting. If you stop a turn or it fails, the client saves what was done so far, so the model still knows about it.

```text
decode/
├── cli/            Terminal client
│   ├── tui/        Textual app, menus, themes and keyboard handling
│   ├── approvals.py     Approval gate and diff previews for mutating tools
│   ├── chat_client.py   Streaming and the tool loop
│   ├── local_tools.py   The seven tools
│   └── oauth.py    Browser sign-in
├── server/         FastAPI server
│   ├── routes/     auth, billing, chat and sessions
│   └── lib/        Model streaming, credits and the ledger
├── db/             SQLAlchemy models and engine
└── shared/         Models, message formats and tool definitions
tests/              Test suite
```

### API

Interactive docs are at `http://localhost:3000/docs` while the server is running.

| Endpoint | Purpose |
|---|---|
| `POST /chat` | Send messages and stream the reply as server-sent events |
| `GET /sessions`, `POST /sessions`, `GET /sessions/{id}` | List, create and read sessions |
| `POST /sessions/{id}/messages` | Save a turn that was stopped or failed |
| `GET /billing/balance` | Credit balance |
| `/auth/oauth/authorize`, `/auth/oauth/token` | Sign-in with OAuth and PKCE |

Chat, session and balance requests need a bearer token. Creating a session or chatting also needs credits, and returns `402` without them. One credit is US$0.01, and each model call is rounded up to a whole credit.

## Security

**In BUILD mode, Decode asks for approval before editing files or running shell commands**, showing a diff or command preview with **Deny** selected by default (you can choose *Deny*, *Allow once*, or *Always allow this* for the session). Still use it on projects under version control, and use PLAN mode when you only want advice.

- File tools can't leave the project folder. Shell commands can.
- File contents the agent reads are sent to the model provider you chose.
- `readFile` and `grep` refuse files that usually hold secrets, such as `.env` and private keys. Shell commands in BUILD mode can still read them.
- API keys stay on the server and are never sent to the client.
- Users can only see their own sessions.

### Before you deploy it

Decode is ready for local use. Before exposing the server to other people, you must:

- [ ] Replace the sign-in page in `decode/server/routes/auth.py`. It accepts any username without a password.
- [ ] Remove or restrict `POST /billing/grant`, which gives credits to any signed-in user, and connect a payment provider.
- [ ] Set a strong `JWT_SECRET` and serve the API over HTTPS.
- [ ] Use PostgreSQL, and a migration tool such as Alembic for later schema changes.
- [ ] Run a single server process, or move pending sign-in codes out of memory into shared storage.

## Development

```bash
uv sync
uv run pytest
```

The tests need no API key, database or running server.

## Troubleshooting

| Problem | Fix |
|---|---|
| `Cannot reach the Decode server` | Start the server, and check that `API_URL` matches its port |
| `Unauthorized. Run /login to continue.` | Run `/login`. Changing `JWT_SECRET` signs everyone out |
| `No credits remaining` | Run `/upgrade` |
| An authentication error from the model | Add that provider's key to `.env` and restart the server |
| `password authentication failed` at startup | The password in `DATABASE_URL` doesn't match, or the user doesn't exist. See [PostgreSQL](#postgresql) |
| `decode` is not recognized | Activate the virtual environment first |
