import { useState, useMemo, useRef } from 'react';
import { filterCommands } from './filter-commands.ts';
import type { Command } from './types.ts';
import { useKeyboard } from '@opentui/react';
import type { ScrollBoxRenderable } from '@opentui/core';

// Describes the public API exposed by this custom hook.
type UseCommandMenuReturn = {
    showCommandMenu: boolean;
    commandQuery: string;
    selectedCommandIndex: number;
    scrollBoxRef: React.RefObject<ScrollBoxRenderable | null>;
    handleInputChange: (input: string) => void;
    resolveCommand: (index: number) => Command | undefined;
    setSelectedCommandIndex: (index: number) => void;
};

export function useCommandMenu(): UseCommandMenuReturn {
    // Track whether the command menu should be visible, what text the user entered, and which result is highlighted.
    const [showCommandMenu, setShowCommandMenu] = useState(false);
    const [textValue, setTextValue] = useState('');
    const [selectedCommandIndex, setSelectedCommandIndex] = useState(0);
    const scrollBoxRef = useRef<ScrollBoxRenderable | null>(null);

    // Only treat the input as a command query when the menu is active and the user typed a slash-prefixed command.
    const commandQuery = showCommandMenu && textValue.startsWith('/') ? textValue.slice(1) : '';
    // Memoize the filtered commands so the list is recomputed only when the query changes.
    const filteredCommands = useMemo(() => filterCommands(commandQuery), [commandQuery]);

    const handleInputChange = (input: string) => {
        // Keep the latest input text and reset the highlight to the first result whenever the user edits the query.
        setTextValue(input);
        setSelectedCommandIndex(0);
        // TODO: jump back to the top of the list when input changes.
        scrollBoxRef.current?.scrollTo(0);

        const prefix = input.startsWith('/') ? input.slice(1) : null;

        // Show the menu only for slash-prefixed input that does not include a space, which indicates a command prefix.
        if (prefix != null && !prefix.includes(' ')) {
            setShowCommandMenu(true);
        } else {
            setShowCommandMenu(false);
        }
    };

    const resolveCommand = (index: number): Command | undefined => {
        if (index < 0 || index >= filteredCommands.length) {
            return undefined;
        }

        const command = filteredCommands[index];
        if (command) {
            // Hide the menu once a command has been selected from the list.
            setShowCommandMenu(false);
        }

        return command;
    };

    useKeyboard((key) => {
        if (!showCommandMenu) {
            return;
        }

        if (key.name === 'escape') {
            key.preventDefault?.();
            setShowCommandMenu(false);
            return;
        }

        if (key.name === 'up') {
            key.preventDefault?.();
            setSelectedCommandIndex((prevIndex) => {
                const newIndex = Math.max(prevIndex - 1, 0);
                const scrollBox = scrollBoxRef.current;
                if (scrollBox && newIndex < scrollBox.scrollTop) {
                    scrollBox.scrollTo(newIndex);
                }
                return newIndex;
            });
            return;
        }

        if (key.name === 'down') {
            key.preventDefault?.();
            setSelectedCommandIndex((prevIndex) => {
                if (filteredCommands.length === 0) {
                    return 0;
                }

                const newIndex = Math.min(prevIndex + 1, filteredCommands.length - 1);
                const scrollBox = scrollBoxRef.current;
                if (scrollBox) {
                    const viewportHeight = scrollBox.height;
                    const visibleEnd = scrollBox.scrollTop + viewportHeight - 1;
                    if (newIndex > visibleEnd) {
                        scrollBox.scrollTo(newIndex);
                    }
                }
                return newIndex;
            });
        }
    });
    
    return {
        showCommandMenu,
        commandQuery,
        selectedCommandIndex,
        scrollBoxRef,
        handleInputChange,
        resolveCommand,
        setSelectedCommandIndex,
    };
}

