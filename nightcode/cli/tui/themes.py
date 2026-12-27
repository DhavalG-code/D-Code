from dataclasses import dataclass


@dataclass(frozen=True)
class ThemeColors:
    primary: str
    plan_mode: str
    thinking: str
    success: str
    error: str
    background: str
    surface: str


@dataclass(frozen=True)
class Theme:
    name: str
    colors: ThemeColors


THEMES: tuple[Theme, ...] = (
    Theme("Nightfox", ThemeColors("#56D6C2", "#CF8EF4", "#CF8EF4", "#82E0AA", "#E74C5E", "#0D0D12", "#1A1A24")),
    Theme("Catppuccin Mocha", ThemeColors("#E0AF68", "#9D7CD8", "#9D7CD8", "#73DACA", "#F7768E", "#11111B", "#1E1E2E")),
    Theme("Dracula", ThemeColors("#BD93F9", "#FF79C6", "#FF79C6", "#50FA7B", "#FF5555", "#282A36", "#343746")),
    Theme("Tokyo Night", ThemeColors("#7AA2F7", "#BB9AF7", "#BB9AF7", "#9ECE6A", "#F7768E", "#1A1B26", "#24283B")),
    Theme("Nord", ThemeColors("#EBCB8B", "#B48EAD", "#B48EAD", "#A3BE8C", "#BF616A", "#2E3440", "#3B4252")),
    Theme("Hacker Terminal", ThemeColors("#00E5A0", "#D946EF", "#D946EF", "#4ADE80", "#F43F5E", "#050505", "#131313")),
)

DEFAULT_THEME = THEMES[0]


def find_theme(name: str) -> Theme:
    return next((t for t in THEMES if t.name.lower() == name.lower()), DEFAULT_THEME)
