import type { Command } from "./types.ts"

export const COMMANDS: Command[] = [
    {
        name: "New Session",
        description: "Create a new session",
        value: "/new",
        action: (context) => {
            context.new();
        }
    },
    {
        name: "Open Session",
        description: "Open an existing session",
        value: "/open",
        action: (context) => {
            context.open("");
        }
    },
    {
        name: "Exit Session",
        description: "Exit the current session",
        value: "/exit",
        action: (context) => {
            context.exit();
        }
    },
    {
        name: "Help",
        description: "Show help information",
        value: "/help",
        action: (context) => {
            context.help();
        }
    },
]