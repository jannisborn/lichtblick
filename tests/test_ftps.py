from io import BytesIO

import pytest
from fastapi.testclient import TestClient
from PIL import Image

import library as lib
from app import app
from ftps import FTPS, validate
from password import digest
from tests.ftps_fixture import server_fixture


@pytest.mark.parametrize("machine", [True, False])
def test_ftps(tmp_path, monkeypatch, machine):
    root = tmp_path / "share"
    folder = root / "Fotos" / "2026" / "Zürich #1"
    folder.mkdir(parents=True)
    image = folder / "Frühling 1.jpg"
    Image.effect_noise((2200, 1400), 45).save(image, progressive=True)
    with server_fixture(tmp_path, root, machine=machine) as (env, commands):
        for k, v in env.items():
            monkeypatch.setenv(k, v)
        monkeypatch.setenv("FTPS_ROOT", "/Fotos/")
        monkeypatch.setenv("PHOTO_PASSWORD", "abcd:" + digest("test", "abcd"))
        monkeypatch.setattr(lib, "STATE", tmp_path / "state")
        monkeypatch.setattr(lib, "share", FTPS())
        lib.STOP.clear()
        lib.init()
        lib.scan()
        client = TestClient(app, base_url="https://testserver")
        assert client.post("/api/login", json={"password": "test"}).is_success
        assert (
            client.get("/api/photos").json()["items"][0]["path"]
            == "2026/Zürich #1/Frühling 1.jpg"
        )
        assert commands.count("USER") == commands.count("OPTS") == 1
        assert "PROT" in commands and "PASV" in commands
        lib.scan()
        assert commands.count("RETR") == 1
        for kind, n in [("thumb", 320), ("preview", 1920)]:
            r = client.get("/api/image/1/" + kind)
            assert Image.open(BytesIO(r.content)).width == n
        assert client.get("/api/image/1/original").content == image.read_bytes()
        lib.share.close()
    with pytest.raises(OSError):
        lib.scan()
    assert client.get("/api/image/1/thumb").status_code == 200


def test_ftps_security(tmp_path, monkeypatch):
    with server_fixture(tmp_path, tmp_path) as (env, commands):
        for k, v in env.items():
            monkeypatch.setenv(k, v)
        monkeypatch.delenv("FTPS_CA_FILE")
        with pytest.raises(OSError):
            list(FTPS().entries(""))
        assert "USER" not in commands
        monkeypatch.setenv("FTPS_CA_FILE", env["FTPS_CA_FILE"])
        monkeypatch.setenv("FTPS_PASSWORD", "wrong")
        with pytest.raises(OSError):
            list(FTPS().entries(""))
    for bad in ("..", "test/../file.jpg", "x\r\nDELE y", "/x", "x\\y", "a//b"):
        with pytest.raises(ValueError):
            validate(bad)


def test_prefix_reuses_login_and_checks_size(tmp_path, monkeypatch):
    root = tmp_path / "share"
    root.mkdir()
    size = 8_000_000
    with (root / "sample.jpg").open("wb") as file:
        file.truncate(size)
    with server_fixture(tmp_path, root) as (env, commands):
        for k, v in env.items():
            monkeypatch.setenv(k, v)
        share = FTPS()
        try:
            for _ in range(2):
                with share.original({"path": "sample.jpg", "size": size}) as stream:
                    assert len(stream.read(4096)) == 4096
            assert commands.count("USER") == commands.count("OPTS") == 1
            assert commands.count("RETR") == 2
            with (
                pytest.raises(OSError),
                share.original({"path": "sample.jpg", "size": 4}) as stream,
            ):
                stream.read(8)
        finally:
            share.close()
