import json
import os
from pathlib import Path

AUTH_DIR = Path.home() / ".nightcode"
AUTH_FILE = AUTH_DIR / "auth.json"


def get_auth(auth_file: Path = AUTH_FILE) -> str | None:
    try:
        data = json.loads(auth_file.read_text(encoding="utf-8"))
        token = data.get("token")
        return token if isinstance(token, str) and token else None
    except Exception:
        return None


def save_auth(token: str, auth_file: Path = AUTH_FILE) -> None:
    auth_dir = auth_file.parent
    auth_dir.mkdir(parents=True, exist_ok=True)
    try:
        os.chmod(auth_dir, 0o700)
    except OSError:
        pass
    auth_file.write_text(json.dumps({"token": token}), encoding="utf-8")
    try:
        os.chmod(auth_file, 0o600)
    except OSError:
        pass


def clear_auth(auth_file: Path = AUTH_FILE) -> None:
    try:
        auth_file.unlink()
    except FileNotFoundError:
        pass
