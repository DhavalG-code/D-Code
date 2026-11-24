import { TextAttributes } from "@opentui/core";

export function StatusBar() {
  return (
    <box gap={1} flexDirection="row" alignItems="center" paddingY={0}>
      <text fg="cyan" attributes={TextAttributes.BOLD}>
        Build
      </text>
      <text attributes={TextAttributes.DIM} fg="gray">
        ▸
      </text>
      <text fg="white" attributes={TextAttributes.BOLD}>
        opus-4.6
      </text>
    </box>
  );
}