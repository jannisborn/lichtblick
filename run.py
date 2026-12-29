"""Start the production gallery or check its FTPS credentials."""

import argparse
import hmac
import os
import re
import time
from pathlib import Path

import uvicorn

import ftps
from password import digest


def settings(path):
    required = {
        "PHOTO_PASSWORD",
        "FTPS_HOST",
        "FTPS_USER",
        "FTPS_PASSWORD",
        "FTPS_ROOT",
    }
    allowed = required | {"FTPS_PORT", "FTPS_CA_FILE", "TZ", "SCAN_SECONDS"}
    values = {}
    with path.open(encoding="utf-8") as file:
        if os.fstat(file.fileno()).st_mode & 0o027:
            raise SystemExit("Restrict settings file permissions to 0600 or 0640.")
        for number, line in enumerate(file, 1):
            if not line.strip() or line.startswith("#"):
                continue
            key, _, value = line.rstrip("\n").partition("=")
            if key not in allowed or key in values or not value or "\0" in value:
                raise SystemExit(f"Invalid or empty setting on line {number}.")
            values[key] = value
    if missing := required - values.keys():
        raise SystemExit("Missing settings: " + ", ".join(sorted(missing)))
    if not re.fullmatch("[a-f0-9]{32}:[a-f0-9]{64}", values["PHOTO_PASSWORD"]):
        raise SystemExit("Generate PHOTO_PASSWORD with password.py.")
    salt, hashed = values["PHOTO_PASSWORD"].split(":")
    if hmac.compare_digest(digest(values["FTPS_PASSWORD"], salt), hashed):
        raise SystemExit("Use different gallery and FTPS passwords.")
    return values


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("command", choices=["check", "serve", "unlock"])
    parser.add_argument(
        "--file", type=Path, default=Path("/etc/lichtblick/.secrets.txt")
    )
    args = parser.parse_args()
    os.environ.update(settings(args.file))
    os.environ.pop("PHOTO_DEV", None)
    os.environ["REQUIRE_FTPS"] = "1"
    time.tzset()
    if args.command == "check":
        ftps.check()
    elif args.command == "unlock":
        import library as lib

        with lib.db() as db:
            db.execute("delete from login_failures")
        print("All gallery login blocks and failure counters cleared.")
    else:
        uvicorn.run(
            "app:app",
            host="127.0.0.1",
            port=8765,
            access_log=False,
            proxy_headers=False,
            limit_concurrency=32,
        )
