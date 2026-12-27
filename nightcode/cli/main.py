from dotenv import load_dotenv
from nightcode.cli.tui.app import NightCodeApp


def main() -> None:
    load_dotenv()
    NightCodeApp().run()


if __name__ == "__main__":
    main()
