import hashlib
import os
from getpass import getpass


def digest(password, salt):
    return hashlib.pbkdf2_hmac(
        "sha256", password.encode(), bytes.fromhex(salt), 600000
    ).hex()


if __name__ == "__main__":
    password = getpass("Gallery password (12+ characters): ")
    if len(password) < 12 or password != getpass("Repeat: "):
        raise SystemExit("Too short or mismatched")
    salt = os.urandom(16).hex()
    print(f"PHOTO_PASSWORD={salt}:{digest(password, salt)}")
