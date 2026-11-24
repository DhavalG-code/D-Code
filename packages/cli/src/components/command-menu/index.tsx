import type { RefObject } from "react";
import { COMMANDS } from "./command.tsx";
import { type ScrollBoxRenderable } from "@opentui/core";
import { filterCommands } from "./filter-commands.ts";

const MAX_COMMANDS_DISPLAYED = 8; // Maximum number of commands to display at once

const COMMAND_COL_WIDTH = Math.max(...COMMANDS.map((cmd) => cmd.name.length)) + 4; // Width of the command column

type CommandMenuProps = {
    query: string;
    selectedIndex: number;
    scrollBoxRef: RefObject<ScrollBoxRenderable | null>;
    onCommandSelect: (index: number) => void;
    onExecuteCommand: (index: number) => void;
};

export function CommandMenu({
    query,
    selectedIndex,
    scrollBoxRef,
    onCommandSelect,
    onExecuteCommand,
}: CommandMenuProps) {
    const filteredCommands = filterCommands(query);
    const visibleCommands = Math.min(filteredCommands.length, MAX_COMMANDS_DISPLAYED);
    
    if(filteredCommands.length === 0) {
        return (
            <box
                paddingX={1}
                >
                <text fg="gray">No commands found</text>
            </box>
        );
    }

    return (
        <scrollbox ref={scrollBoxRef} height={visibleCommands} width="100%">
            {filteredCommands.slice(0, visibleCommands).map((command, index) => {
                const isSelected = index === selectedIndex;

                return (
                    <box
                        key={command.value}
                        paddingX={1}
                        paddingY={0}
                        backgroundColor={isSelected ? "cyan" : undefined}
                        overflow="hidden"
                        height={2}
                        flexDirection="column"
                        justifyContent="center"
                        onMouseMove={() => onCommandSelect(index)}
                        onMouseDown={() => onExecuteCommand(index)}
                    >
                        <box width="100%" overflow="hidden">
                            <text fg={isSelected ? "black" : "white"} selectable={false}>
                                {command.value}
                            </text>
                        </box>
                        <box width="100%" overflow="hidden">
                            <text fg={isSelected ? "black" : "gray"} selectable={false}>
                                {command.description}
                            </text>
                        </box>
                    </box>
                );
            })}
        </scrollbox>
    );
}

