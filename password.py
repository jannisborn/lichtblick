import argparse
import hashlib
import os
import tempfile
from getpass import getpass
from pathlib import Path


def digest(password, salt):
    return hashlib.pbkdf2_hmac(
        "sha256", password.encode(), bytes.fromhex(salt), 600000
    ).hex()


def change(path, line, password):
    lines = path.read_text(encoding="utf-8").splitlines()
    if f"FTPS_PASSWORD={password}" in lines:
        raise SystemExit("Use different gallery and FTPS passwords.")
    matches = [
        i for i, value in enumerate(lines) if value.startswith("PHOTO_PASSWORD=")
    ]
    if len(matches) != 1:
        raise SystemExit("Expected exactly one PHOTO_PASSWORD entry.")
    lines[matches[0]] = line
    info = path.stat()
    with tempfile.NamedTemporaryFile(
        dir=path.parent, mode="w", encoding="utf-8", delete=False
    ) as tmp:
        try:
            tmp.write("\n".join(lines) + "\n")
            tmp.flush()
            os.fchown(tmp.fileno(), info.st_uid, info.st_gid)
            os.fchmod(tmp.fileno(), info.st_mode & 0o640)
            os.replace(tmp.name, path)
        finally:
            Path(tmp.name).unlink(missing_ok=True)
    print("Gallery password changed. Restart the backend to apply it.")


def main():
    parser = argparse.ArgumentParser()
    actions = parser.add_mutually_exclusive_group()
    actions.add_argument(
        "--change", action="store_true", help="Update the server gallery password"
    )
    actions.add_argument("--init", type=Path, help="Create a new private settings file")
    args = parser.parse_args()
    path = args.init
    password = getpass("Gallery password (6+ characters): ")
    if not 6 <= len(password) <= 512 or password != getpass("Repeat: "):
        raise SystemExit("Too short, too long or mismatched")
    salt = os.urandom(16).hex()
    line = f"PHOTO_PASSWORD={salt}:{digest(password, salt)}"
    if args.change:
        return change(Path("/etc/lichtblick/.secrets.txt"), line, password)
    if path is None:
        print(line)
        return
    os.umask(0o077)
    try:
        with path.open("x", encoding="utf-8") as file:
            print(line, file=file)
            print("FTPS_HOST=\nFTPS_PORT=21\nFTPS_USER=\nFTPS_PASSWORD=", file=file)
            print("FTPS_ROOT=/Fotos\nTZ=Europe/Berlin", file=file)
    except FileExistsError:
        raise SystemExit("Settings already exist. Refusing to overwrite.") from None


if __name__ == "__main__":
    main()
