import type { Command } from './types.ts';
import { COMMANDS } from './command.tsx';

export function filterCommands(input: string): Command[] {
    if (!input) {
        return COMMANDS;
    }
    // to filter commands based on the input, we can use the `filter` method on the COMMANDS array
    return COMMANDS.filter((command) => command.name.toLowerCase().startsWith(input.toLowerCase()));
}
