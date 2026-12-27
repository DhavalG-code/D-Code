from dotenv import load_dotenv
from decode.cli.tui.app import DecodeApp


def main() -> None:
    load_dotenv()
    DecodeApp().run()


if __name__ == "__main__":
    main()
