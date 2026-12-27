from dataclasses import dataclass


@dataclass(frozen=True)
class SlashCommand:
    name: str
    description: str
    value: str


COMMANDS: tuple[SlashCommand, ...] = (
    SlashCommand("new", "Start a new conversation", "/new"),
    SlashCommand("agents", "Switch between BUILD and PLAN modes", "/agents"),
    SlashCommand("models", "Select AI model for generation", "/models"),
    SlashCommand("sessions", "Browse past sessions", "/sessions"),
    SlashCommand("theme", "Change color theme", "/theme"),
    SlashCommand("login", "Sign in with your browser", "/login"),
    SlashCommand("logout", "Sign out of your account", "/logout"),
    SlashCommand("upgrade", "Buy more credits", "/upgrade"),
    SlashCommand("usage", "Open billing portal in your browser", "/usage"),
    SlashCommand("exit", "Quit the application", "/exit"),
)


def filter_commands(query: str) -> list[SlashCommand]:
    q = query.lstrip("/").strip().lower()
    if not q:
        return list(COMMANDS)
    return [c for c in COMMANDS if q in c.name.lower() or q in c.description.lower()]
