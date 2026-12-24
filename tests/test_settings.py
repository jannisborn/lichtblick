import os
import subprocess
import sys
from pathlib import Path

import pytest

import password
from run import settings
from tests.ftps_fixture import server_fixture


def test_private_settings(tmp_path, monkeypatch):
    file = tmp_path / ".secrets.txt"
    gallery = "abcdef"
    monkeypatch.setattr(password, "getpass", lambda _: gallery)
    monkeypatch.setattr(sys, "argv", ["password.py", "--init", str(file)])
    mask = os.umask(0o022)
    try:
        password.main()
        with pytest.raises(SystemExit, match="overwrite"):
            password.main()
    finally:
        os.umask(mask)
    assert file.stat().st_mode & 0o077 == 0
    assert gallery not in file.read_text()
    with pytest.raises(SystemExit, match="empty"):
        settings(file)
    first = file.read_text().splitlines()[0]
    with server_fixture(tmp_path, tmp_path) as (env, _):
        file.write_text(first + "".join(f"\n{k}={v}" for k, v in env.items()))
        result = subprocess.run(
            [
                sys.executable,
                Path(password.__file__).with_name("run.py"),
                "check",
                "--file",
                file,
            ],
            check=True,
            capture_output=True,
            text=True,
        )
        assert "FTPS OK" in result.stdout
        assert env["FTPS_PASSWORD"] not in result.stdout + result.stderr
    original = file.read_text()
    for value in ["a#b $=c'!", gallery]:
        file.write_text(original.replace(env["FTPS_PASSWORD"], value))
        if value == gallery:
            with pytest.raises(SystemExit, match="different"):
                settings(file)
        else:
            assert settings(file)["FTPS_PASSWORD"] == value
    file.chmod(0o644)
    with pytest.raises(SystemExit, match="permissions"):
        settings(file)


def test_short_gallery_password(monkeypatch):
    monkeypatch.setattr(password, "getpass", lambda _: "abcde")
    monkeypatch.setattr(sys, "argv", ["password.py"])
    with pytest.raises(SystemExit, match="Too short"):
        password.main()


def test_change_password(tmp_path):
    path = tmp_path / ".secrets.txt"
    original = "FTPS_PASSWORD=special=# abc\nPHOTO_PASSWORD=old\nFTPS_ROOT=/Fotos\n"
    path.write_text(original)
    path.chmod(0o640)
    with pytest.raises(SystemExit, match="different"):
        password.change(path, "PHOTO_PASSWORD=new", "special=# abc")
    assert path.read_text() == original
    password.change(path, "PHOTO_PASSWORD=new", "another")
    assert path.read_text() == original.replace("=old", "=new")
    assert path.stat().st_mode & 0o777 == 0o640
    assert list(tmp_path.iterdir()) == [path]
