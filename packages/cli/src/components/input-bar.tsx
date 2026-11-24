import type { KeyBinding } from "@opentui/core";
import { StatusBar } from "../components/status-bar";
import { CommandMenu } from "./command-menu";


type Props = {
  onSubmit: (input: string) => void;
  disabled?: boolean;
};

export const keyBindings: KeyBinding[] = [
  { name: "return", action: "submit" },
  { name: "return", shift: true, action: "newline" },
  { name: "left", action: "move-left" },
  { name: "right", action: "move-right" },
  { name: "up", action: "move-up" },
  { name: "down", action: "move-down" }
];


export function InputBar({ onSubmit, disabled = false }: Props) {
  
  return (
    <box alignItems="center" width="100%">
      <box width="100%" paddingX={0} paddingY={0}  >
        <box
          position="relative"
          justifyContent="center"
          paddingX={1}
          paddingY={1}
          backgroundColor="#1f2937"

          width="100%"
          gap={1}
          border = {["left"]} borderColor="cyan"
        >
          {true && (
            <box
              position="absolute"
              left={0}
              bottom="100%"
              backgroundColor="#1f2937"
              zIndex={10}
              width="100%"
              >
                <CommandMenu
                query=""
                selectedIndex={0}
                scrollBoxRef={{ current: null }}
                onCommandSelect={() => {}}
                onExecuteCommand={() => {}}
              />

                </box>


          )}
          <textarea
            focused={!disabled}
            width="100%"
            height={3}
            placeholder="Start Building..."
            keyBindings={keyBindings}
          />
          <StatusBar />
        </box>
        
      </box>
    </box>
  );
}