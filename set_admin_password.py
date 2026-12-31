"""Set or change the admin password.

    .venv\\Scripts\\python set_admin_password.py

Asks for the new password (typing is hidden) and stores only its hash in
.env. Restart the server afterwards.
"""

from __future__ import annotations

import getpass
import hashlib
import secrets
import sys
from pathlib import Path

ENV_FILE = Path(__file__).resolve().parent / ".env"
ROUNDS = 600_000


def hash_password(password: str) -> str:
    salt = secrets.token_bytes(16)
    digest = hashlib.pbkdf2_hmac("sha256", password.encode(), salt, ROUNDS)
    return f"pbkdf2_sha256${ROUNDS}${salt.hex()}${digest.hex()}"


def set_env_value(key: str, value: str) -> None:
    lines = ENV_FILE.read_text(encoding="utf-8").splitlines() if ENV_FILE.exists() else []
    lines = [line for line in lines if not line.startswith(f"{key}=")]
    lines.append(f"{key}={value}")
    ENV_FILE.write_text("\n".join(lines) + "\n", encoding="utf-8")


def main() -> None:
    # A password can be piped in (for scripted setup); otherwise it is typed, hidden.
    if sys.stdin.isatty():
        password = getpass.getpass("New admin password: ")
        if password != getpass.getpass("Type it again: "):
            sys.exit("The two passwords did not match. Nothing was changed.")
    else:
        password = sys.stdin.readline().rstrip("\r\n")
    if len(password) < 8:
        sys.exit("Please use at least 8 characters. Nothing was changed.")
    set_env_value("ADMIN_PASSWORD_HASH", hash_password(password))
    print("Admin password updated in .env. Restart the server to apply it.")


if __name__ == "__main__":
    main()
