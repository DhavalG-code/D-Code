export function Header() {
  return (
    <box justifyContent="center" alignItems="center" paddingY={1}>
      <box
        justifyContent="center"
        alignItems="center"
        gap={1}
        flexDirection="row"
        paddingX={2}
        paddingY={1}
      >
        <ascii-font font="block" text="D" color="gray" />
        <ascii-font font="tiny" text="-" color="gray" />
        <ascii-font font="block" text="CODE" color="white" />
      </box>
    </box>
  );
}
