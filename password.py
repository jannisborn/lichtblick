import argparse
import hashlib
import os
from getpass import getpass
from pathlib import Path


def digest(password, salt):
    return hashlib.pbkdf2_hmac(
        "sha256", password.encode(), bytes.fromhex(salt), 600000
    ).hex()


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--init", type=Path, help="Create a new private settings file")
    path = parser.parse_args().init
    password = getpass("Gallery password (12+ characters): ")
    if len(password) < 12 or password != getpass("Repeat: "):
        raise SystemExit("Too short or mismatched")
    salt = os.urandom(16).hex()
    line = f"PHOTO_PASSWORD={salt}:{digest(password, salt)}"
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
