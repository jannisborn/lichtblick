import os
from concurrent.futures import ThreadPoolExecutor
from io import BytesIO

import pytest
from fastapi.testclient import TestClient
from PIL import Image

import library as lib
from app import app
from password import digest


@pytest.fixture
def share(tmp_path, monkeypatch):
    root = tmp_path / "share"
    root.mkdir()
    (root / ".gallery-id").write_text("local")
    monkeypatch.setattr(lib.local, "ROOT", root)
    monkeypatch.setattr(lib, "share", lib.local)
    monkeypatch.setattr(lib, "STATE", tmp_path / "state")
    monkeypatch.delenv("PHOTO_ID", raising=False)
    monkeypatch.setenv("PHOTO_PASSWORD", "abcd:" + digest("test", "abcd"))
    lib.STOP.clear()
    lib.init()
    return root


def photo(path):
    im = Image.new("RGB", (2500, 1200), "red")
    exif = Image.Exif()
    exif[274] = 6
    exif[34665] = {36867: "2023:05:04 01:02:03"}
    im.save(path, exif=exif)


def test_api(share):
    folder = share / "Älbum"
    folder.mkdir()
    photo(folder / "Familie.jpg")
    for i in range(63):
        os.link(folder / "Familie.jpg", folder / f"{i}.jpg")
    lib.scan()
    client = TestClient(app, base_url="https://testserver")
    for path in [
        "status",
        "folders",
        "photos",
        "image/1/thumb",
        "image/1/preview",
        "image/1/original",
    ]:
        assert client.get("/api/" + path).status_code == 401
    assert client.post("/api/login", json={"password": "bad"}).status_code == 401
    login = client.post("/api/login", json={"password": "test"})
    assert all(
        k in login.headers["set-cookie"].lower()
        for k in ("httponly", "secure", "samesite=strict")
    )
    assert client.get("/api/folders").json()["items"] == ["Älbum"]
    rows = client.get("/api/photos", params={"q": "älbum", "month": "2023-05"}).json()
    assert rows["more"] and len(rows["items"]) == 60
    last = rows["items"][-1]
    rest = client.get(
        "/api/photos", params={"before": last["taken"], "last": last["id"]}
    ).json()
    assert len(rest["items"]) == 4 and not rest["more"]
    assert last["width"] == 1200 and last["height"] == 2500
    for kind, n in [("thumb", 320), ("preview", 1920)]:
        r = client.get("/api/image/1/" + kind)
        assert r.headers["cache-control"] == "private, no-store"
        im = Image.open(BytesIO(r.content))
        assert im.format == "WEBP" and im.height == n
    assert (
        client.get("/api/image/1/original").content
        == (folder / "Familie.jpg").read_bytes()
    )
    assert client.get("/api/image/1/unknown").status_code == 422
    assert client.get("/api/photos?folder=../").json()["items"] == []
    client.post("/api/logout")
    assert client.get("/api/image/1/thumb").status_code == 401


def test_recovery(share, monkeypatch):
    photo(share / "x.jpg")
    photo(share / "y.jpg")
    lib.scan()
    with lib.db() as c:
        row = c.execute("select * from photos where path='x.jpg'").fetchone()
    calls = []
    real = lib.local.original

    def counted(r):
        calls.append(1)
        return real(r)

    monkeypatch.setattr(lib.local, "original", counted)
    with ThreadPoolExecutor(10) as pool:
        results = list(pool.map(lambda _: lib.render(row, True), range(20)))
    assert len(calls) == 1 and len(set(results)) == 1
    offline = share.rename(share.parent / "offline")
    lib.init()
    with pytest.raises(OSError):
        lib.scan()
    assert lib.render(row, True) == results[0]
    with pytest.raises(OSError):
        lib.render(row, False)
    offline.rename(share)
    Image.new("RGB", (400, 400), "blue").save(share / "x.jpg")
    lib.scan()
    with lib.db() as c:
        new = c.execute("select * from photos where path='x.jpg'").fetchone()
    assert lib.render(new, True) != results[0]
    (share / "x.jpg").unlink()
    lib.scan()
    lib.scan()
    with lib.db() as c:
        assert c.execute("select count(*) from photos").fetchone()[0] == 1
    (share / "y.jpg").unlink()
    lib.scan()
    lib.scan()
    assert lib.status == "review"
    with lib.db() as c:
        assert c.execute("select count(*) from photos").fetchone()[0] == 1


def test_symlinks(share):
    folder = share / "pics"
    folder.mkdir()
    photo(folder / "1.jpg")
    (share / "link").symlink_to(folder)
    lib.scan()
    with lib.db() as c:
        rows = c.execute("select * from photos").fetchall()
    assert len(rows) == 1
    folder.rename(share.parent / "outside")
    folder.symlink_to(share.parent / "outside")
    with pytest.raises(OSError):
        lib.local.original(rows[0])
    with pytest.raises(ValueError), lib.local.directory("../outside"):
        pass


def test_lru(share, monkeypatch):
    monkeypatch.setattr(lib, "CACHE_LIMIT", 9)
    for k in "tab":
        lib.store(k, k == "t", b"123")
    lib.cached("a")
    lib.store("c", False, b"456")
    assert lib.cached("t") and lib.cached("a") and not lib.cached("b")
    lib.store("d", True, b"123456")
    assert not lib.cached("a") and not lib.cached("c")
    lib.store("e", False, b"12")
    assert not lib.cached("e")


@pytest.mark.skipif(not os.getenv("FULL_CACHE"), reason="writes 450 MB")
def test_full_capacity(share):
    for i in range(91):
        lib.store(str(i), False, b"x" * 5_000_000)
    assert not lib.cached("0") and lib.cached("90")
    with lib.db(True) as c:
        assert c.execute("select bytes from usage").fetchone()[0] == 440_000_000
    total = sum(p.stat().st_size for p in lib.STATE.iterdir())
    print("full state bytes", total)
    assert total < 500_000_000


def test_embedded(share):
    import piexif

    small = BytesIO()
    Image.new("RGB", (400, 240), "green").save(small, format="JPEG")
    Image.new("RGB", (2000, 1200), "red").save(
        share / "x.jpg", exif=piexif.dump({"1st": {}, "thumbnail": small.getvalue()})
    )
    lib.scan()
    with lib.db() as c:
        row = c.execute("select * from photos").fetchone()
    assert lib.cached(lib.cache_key(row, True))  # extracted while reading metadata
    thumb = Image.open(BytesIO(lib.render(row, True)))
    assert thumb.width == 320 and thumb.getpixel((1, 1))[1] > 100
    assert Image.open(BytesIO(lib.render(row, False))).getpixel((1, 1))[0] > 200


def test_restart_during_outage(share, monkeypatch):
    import subprocess
    import sys
    import time

    photo(share / "x.jpg")
    monkeypatch.setenv("PHOTO_ROOT", str(share))
    monkeypatch.setenv("PHOTO_STATE", str(lib.STATE))
    # Simulate hard termination with an uncommitted database change.
    subprocess.run(
        [
            sys.executable,
            "-c",
            """
import library as lib, os
lib.init()
lib.scan()
with lib.db() as c:
    row=c.execute('select * from photos').fetchone()
    lib.render(row,True)
    c.execute('delete from photos')
    os._exit(0)
""",
        ],
        check=True,
    )
    share.rename(share.parent / "absent")
    with TestClient(app, base_url="https://testserver") as client:
        client.post("/api/login", json={"password": "test"})
        for _ in range(50):
            s = client.get("/api/status").json()
            if s["state"] == "offline":
                break
            time.sleep(0.02)
        assert s == {"count": 1, "state": "offline"}
        assert client.get("/api/image/1/thumb").status_code == 200
        assert client.get("/api/image/1/preview").status_code == 503
        assert client.get("/api/image/1/original").status_code == 503


def test_login_lockout(share, monkeypatch):
    from types import SimpleNamespace

    import app as gallery

    now = 2_000_000_000
    monkeypatch.setattr(gallery, "time", SimpleNamespace(time=lambda: now))
    monkeypatch.setenv("REQUIRE_FTPS", "1")
    client = TestClient(app, client=("127.0.0.1", 50000), base_url="https://testserver")

    def attempt(password="bad", ip="192.0.2.1"):
        return client.post(
            "/api/login", json={"password": password}, headers={"X-Real-IP": ip}
        )

    assert attempt(ip="").status_code == 503
    assert attempt().status_code == 401
    assert attempt().status_code == 401
    assert attempt("test").status_code == 200
    assert attempt().status_code == 401
    now += 60
    assert attempt().status_code == 401
    now += gallery.DAY - 60
    assert attempt().status_code == 401  # first failure expired
    third = attempt()
    assert third.status_code == 429 and third.headers["Retry-After"] == "86400"
    assert client.get("/api/status").status_code == 200
    lib.init()  # re-open the persistent database like a new worker
    now += 60
    denied = attempt("test")
    assert denied.status_code == 429 and denied.headers["Retry-After"] == "86340"
    assert attempt("test", "192.0.2.2").status_code == 200
    now += gallery.DAY - 60
    assert attempt("test").status_code == 200


def test_untrusted_login_headers(share):
    client = TestClient(app, client=("192.0.2.1", 50000))
    for i, status in enumerate((401, 401, 429, 429)):
        ip = f"192.0.2.{i + 10}"
        r = client.post(
            "/api/login",
            json={"password": "no"},
            headers={"X-Real-IP": ip, "X-Forwarded-For": ip},
        )
        assert r.status_code == status


def test_chronology(share):
    with lib.db() as c:
        c.executemany(
            "insert into photos(path,folder,taken,width,height) values(?,?,?,1,1)",
            [
                (f"album/{i}.jpg", "album", f"2025-03-{1 + i // 10:02d}")
                for i in range(72)
            ],
        )
    client = TestClient(app, base_url="https://testserver")
    assert client.post("/api/login", json={"password": "test"}).is_success
    for newest in (False, True):
        params = {"month": "2025-03", "folder": "album", "q": ".jpg"}
        if newest:
            params["newest"] = "true"
        page = client.get("/api/photos", params=params).json()
        assert page["more"]
        last = page["items"][-1]
        params.update(before=last["taken"], last=last["id"])
        rest = client.get("/api/photos", params=params).json()
        assert not rest["more"]
        ids = [row["id"] for row in page["items"] + rest["items"]]
        assert ids == sorted(range(1, 73), reverse=newest)


def test_recursive_folder_search(share):
    folders = ["Album", "Album/Summer/Trip", "Album2"]
    with lib.db() as c:
        c.executemany(
            "insert into photos(path,folder,taken,width) values(?,?, '2025-01-01',1)",
            [(f"{folder}/Sun.jpg", folder) for folder in folders],
        )
    client = TestClient(app, base_url="https://testserver")
    assert client.post("/api/login", json={"password": "test"}).is_success

    def matches(folder, q):
        result = client.get("/api/photos", params={"folder": folder, "q": q})
        return [item["path"] for item in result.json()["items"]]

    assert matches("Album", "") == ["Album/Sun.jpg"]
    assert matches("Album", "sun") == ["Album/Sun.jpg", "Album/Summer/Trip/Sun.jpg"]
    assert matches("Album", "trip") == ["Album/Summer/Trip/Sun.jpg"]
    assert len(matches("", "sun")) == 3
