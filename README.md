# NightCode (Python)

A terminal AI coding agent. A FastAPI server holds the API keys, sessions and billing;
a Textual client runs the file and shell tools on your machine.

## Setup

```powershell
uv sync
Copy-Item .env.example .env   # then fill in the API key for each provider you use
```

Set `JWT_SECRET` in `.env` to a long random value. It signs the login tokens.

## Run

Start the server in one terminal:

```powershell
uv run uvicorn nightcode.server.app:app --port 3000
```

Start the client in another, with the venv activated, from the project you want to work on:

```powershell
nightcode
```

On first use, run `/login`, then `/upgrade` to add local credits.

## Using PostgreSQL

SQLite is the default and needs no setup. To use PostgreSQL, connect as an admin
(`psql -U postgres`) and create a user and database:

```sql
CREATE USER nightcode WITH PASSWORD 'YOUR_PASSWORD';
CREATE DATABASE nightcode OWNER nightcode;
```

Then set this in `.env` and restart the server:

```
DATABASE_URL=postgresql+asyncpg://nightcode:YOUR_PASSWORD@localhost:5432/nightcode
```

The `+asyncpg` part is required. Characters such as `@`, `:`, `/`, `#` or `%` in the password must
be URL-encoded (`@` becomes `%40`). The server creates its tables on startup. Existing SQLite
data is not copied over.

## Keys and commands

| Input | Action |
| --- | --- |
| `Tab` | Switch PLAN (read-only) / BUILD, or complete the highlighted popup item |
| `Esc` | Close a popup or dialog, otherwise stop the current reply |
| `Ctrl+C` | Close a popup or dialog, clear the prompt, then exit |
| `@path` | Mention a file |
| `/new` `/sessions` | Start or reopen a conversation |
| `/agents` `/models` `/theme` | Switch mode, model or theme |
| `/login` `/logout` | Sign in or out |
| `/upgrade` `/usage` | Add credits, show balance |
| `/exit` | Quit |

## Tests

```powershell
uv run pytest
```

The tests need no API key or running server.

## Local development only

- The sign-in page accepts any username without a password.
- `/billing/grant` gives credits to any signed-in user; no payment provider is connected.
- In BUILD mode the agent edits files and runs shell commands without asking. File tools are
  confined to the project directory, but shell commands are not.
