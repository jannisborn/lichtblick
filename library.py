import hashlib
import os
import shutil
import sqlite3
import time
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing, contextmanager, suppress
from datetime import datetime
from pathlib import Path
from threading import Event, Lock

import psutil

import local
from ftps import FTPS

os.environ["VIPS_CONCURRENCY"] = "1"
import pyvips as v

v.cache_set_max(0)
IMAGE_ERRORS = (OSError, ValueError, v.Error)
share = FTPS() if os.getenv("FTPS_HOST") or os.getenv("REQUIRE_FTPS") else local
STATE = Path(os.environ.get("PHOTO_STATE", "state"))
STOP = Event()
render_lock = Lock()
processor = ThreadPoolExecutor(1)
in_flight = {}
status = "starting"
priority = None
CACHE_LIMIT = 440_000_000
SCAN_RSS_LIMIT = 200_000_000


@contextmanager
def db(cache=False):
    with closing(
        sqlite3.connect(STATE / ("cache.db" if cache else "index.db"), timeout=10)
    ) as c:
        c.row_factory = sqlite3.Row
        c.execute("pragma cache_size=-512")
        page_size = c.execute("pragma page_size").fetchone()[0]
        limit = 470_000_000 if cache else 110_000_000
        c.execute(f"pragma max_page_count={limit // page_size}")
        with c:
            yield c


def init():
    STATE.mkdir(mode=0o700, parents=True, exist_ok=True)
    with db() as c:
        c.executescript("""
        create table if not exists login_failures(
          client blob primary key, previous integer, latest integer, blocked integer);
        create index if not exists login_expiry on login_failures(latest);
        create table if not exists photos(
          id integer primary key autoincrement, path text unique, folder text,
          size integer, modified integer, taken text, width integer, height integer,
          camera text, orientation integer, seen integer, missing integer default 0);
        create index if not exists timeline on photos(taken,id);
        create index if not exists album on photos(folder,taken,id);
        create index if not exists pending on photos(modified) where width is null;
        create index if not exists pending_folder on photos(folder,modified) where width is null;
        create table if not exists folders(path text primary key,parent text,seen integer, todo integer);
        create index if not exists children on folders(parent,path);
        create index if not exists upcoming on folders(todo,path);
        """)
        # Never serve another share's catalogue when the endpoint changes.
        source = share.identity if share is not local else str(local.ROOT)
        c.execute("create table if not exists origin (source text)")
        saved = c.execute("select source from origin").fetchone()
        if saved and saved[0] != source:
            raise RuntimeError("Use fresh PHOTO_STATE for a different source")
        if not saved:
            if (
                share is not local
                and c.execute("select 1 from photos limit 1").fetchone()
            ):
                raise RuntimeError("Use fresh PHOTO_STATE for FTPS")
            c.execute("insert into origin values(?)", (source,))
    with db(True) as c:
        c.executescript("""
        create table if not exists images(key text primary key, thumb integer, used integer, data blob);
        create index if not exists eviction on images(thumb,used);
        create table if not exists usage(bytes integer);
        insert into usage select 0 where not exists(select 1 from usage);
        create trigger if not exists added after insert on images begin
            update usage set bytes=bytes+length(new.data); end;
        create trigger if not exists removed after delete on images begin
            update usage set bytes=bytes-length(old.data); end;
        """)


def cached(key):
    with db(True) as c:
        row = c.execute("select data from images where key=?", (key,)).fetchone()
        if row:
            c.execute("update images set used=? where key=?", (time.time_ns(), key))
            return row[0]


def store(key, thumb, data):
    if (
        len(data) > min(CACHE_LIMIT, 5_000_000)
        or shutil.disk_usage(STATE).free < 25_000_000
    ):
        return
    with db(True) as c:
        # Account for B-tree and page fragmentation as well as payloads.
        page = c.execute("pragma page_size").fetchone()[0]

        def full():
            used = (
                c.execute("pragma page_count").fetchone()[0]
                - c.execute("pragma freelist_count").fetchone()[0]
            )
            return (
                used * page + len(data) > 465_000_000
                or c.execute("select bytes from usage").fetchone()[0] + len(data)
                > CACHE_LIMIT
            )

        while full():
            victim = c.execute(
                "select key,thumb from images order by thumb,used limit 1"
            ).fetchone()
            if not thumb and victim["thumb"]:
                return
            c.execute("delete from images where key=?", (victim[0],))
            c.commit()
        c.execute(
            "insert or ignore into images values(?,?,?,?)",
            (key, thumb, time.time_ns(), data),
        )


@contextmanager
def image_source(row):
    with share.original(row) as f:
        sig = f.read(12)
        if not (
            sig.startswith((b"\xff\xd8", b"\x89PNG\r\n\x1a\n"))
            or sig[8:12] == b"WEBP"
            or sig[4:8] == b"ftyp"
        ):
            raise ValueError
        if share is not local:
            # libvips can replay the header of a sequential source without a second transfer.
            source = v.SourceCustom()
            errors = []

            def read(n):
                nonlocal sig
                if sig:
                    chunk, sig = sig[:n], sig[n:]
                    return chunk
                try:
                    return f.read(n)
                except OSError as error:
                    errors.append(error)
                    return b""

            source.on_read(read)
        else:
            f.seek(0)
            source = v.Source.new_from_descriptor(f.fileno())
        try:
            im = v.Image.new_from_source(source, "", access="sequential")
            if im.width * im.height > 60_000_000 or max(im.width, im.height) > 20000:
                raise ValueError
            yield im, source
        finally:
            if share is not local and errors:
                raise OSError("Interrupted FTPS stream") from None


def field(im, k, default=None):
    return im.get(k) if im.get_typeof(k) else default


def cache_key(row, thumb):
    path_id = hashlib.sha256(row["path"].encode()).hexdigest()
    return f"{path_id}:{row['id']}:{row['modified']}:{row['size']}:{int(thumb)}"


def render(row, thumb):
    key = cache_key(row, thumb)
    if data := cached(key):
        return data
    # Keep libvips allocations on one thread. Share even non-cacheable results.
    with render_lock:
        job = in_flight.get(key)
        if job is None:
            job = in_flight[key] = processor.submit(generate, row, thumb, key)
    try:
        return job.result()
    finally:
        with render_lock:
            if in_flight.get(key) is job:
                del in_flight[key]


def embedded_thumbnail(blob, orientation):
    if not blob or not blob.startswith(b"\xff\xd8"):
        return None
    with suppress(v.Error):
        small = v.Image.new_from_buffer(blob, "")
        if 320 <= max(small.width, small.height) <= 2048:
            small = small.copy()
            small.set_type(v.GValue.gint_type, "orientation", orientation)
            return small.autorot().thumbnail_image(320, size="down")
    return None


def save_embedded(row, blob, orientation):
    # Reuse bytes already in the EXIF header. Never fetch pixels for a background thumbnail.
    with suppress(v.Error, sqlite3.OperationalError):
        small = embedded_thumbnail(blob, orientation)
        if small is not None:
            store(
                cache_key(row, True),
                True,
                small.webpsave_buffer(Q=73, strip=True, effort=1),
            )


def generate(row, thumb, key):
    if data := cached(key):
        return data
    with image_source(row) as (im, source):
        out = (
            embedded_thumbnail(
                field(im, "jpeg-thumbnail-data"), field(im, "orientation", 1)
            )
            if thumb
            else None
        )
        if out is None:
            out = v.Image.thumbnail_source(
                source,
                320 if thumb else 1920,
                size="down",
            )
        data = out.webpsave_buffer(Q=73 if thumb else 84, strip=True, effort=1)
    try:
        store(key, thumb, data)
    except sqlite3.OperationalError:
        pass  # A full cache must not prevent viewing.
    return data


def check():
    global status
    while (
        shutil.disk_usage(STATE).free < 50_000_000
        or shutil.disk_usage("/").free < 300_000_000
        or psutil.virtual_memory().available < 180_000_000
        or psutil.Process().memory_info().rss > SCAN_RSS_LIMIT
    ):
        status = "paused"
        if STOP.wait(15):
            raise InterruptedError
    if STOP.is_set():
        raise InterruptedError
    status = "scanning"


def metadata(c):
    global priority
    row = None
    if priority is not None:
        row = c.execute(
            "select * from photos where width is null and missing=0 and folder=? order by modified desc limit 1",
            (priority,),
        ).fetchone()
        if not row:
            priority = None
    if not row:
        row = c.execute(
            "select * from photos where width is null and missing=0 order by modified desc limit 1"
        ).fetchone()
    if not row:
        return False
    check()
    try:
        with image_source(row) as (im, _):
            orientation = field(im, "orientation", 1)
            w, h = im.width, im.height
            if orientation >= 5:
                w, h = h, w
            date = row["taken"]
            raw = field(im, "exif-ifd2-DateTimeOriginal", "")
            try:
                date = datetime.strptime(raw[:19], "%Y:%m:%d %H:%M:%S").isoformat()
            except ValueError:
                pass
            camera = field(im, "exif-ifd0-Model", "").split(" (")[0][:100]
            embedded = field(im, "jpeg-thumbnail-data")
        if embedded:
            processor.submit(save_embedded, row, embedded, orientation).result()
        c.execute(
            "update photos set width=?,height=?,orientation=?,taken=?,camera=? where id=?",
            (w, h, orientation, date, camera, row["id"]),
        )
    except (ValueError, v.Error):
        c.execute("update photos set width=0 where id=?", (row["id"],))
    c.commit()
    STOP.wait(0.015)
    return True


def scan():
    global status
    check()
    if share is local:
        local.marker()
    generation = time.time_ns()
    with db() as c:
        c.execute("update folders set todo=0 where todo=1")
        c.execute("insert or replace into folders values('',null,?,1)", (generation,))
        c.commit()
        while True:
            check()
            item = (
                c.execute(
                    "select path from folders where todo=1 and path=?", (priority,)
                ).fetchone()
                or c.execute(
                    "select path from folders where todo=1 order by path desc limit 1"
                ).fetchone()
            )
            if not item:
                break
            folder = item[0]
            for i, (name, size, modified) in enumerate(share.entries(folder)):
                if i % 64 == 0:
                    c.commit()
                    check()
                if name.startswith("."):
                    continue
                path = os.path.join(folder, name)
                if size is None:
                    c.execute(
                        "insert or replace into folders values(?,?,?,1)",
                        (path, folder, generation),
                    )
                elif name.lower().endswith(
                    (".jpg", ".jpeg", ".png", ".webp", ".heic", ".heif", ".avif")
                ):
                    date = datetime.fromtimestamp(modified / 1e9).isoformat(
                        timespec="seconds"
                    )
                    c.execute(
                        """insert into photos(path,folder,size,modified,taken,seen) values(?,?,?,?,?,?)
                        on conflict(path) do update set seen=excluded.seen,missing=0,
                        width=case when size=excluded.size and modified=excluded.modified then nullif(width,0) end,
                        taken=case when size=excluded.size and modified=excluded.modified then taken else excluded.taken end,
                        size=excluded.size,modified=excluded.modified""",
                        (path, folder, size, modified, date, generation),
                    )
            c.execute("update folders set todo=0 where path=?", (folder,))
            c.commit()
        if share is local:
            local.marker()
        total, missing = c.execute(
            "select count(*),count(*) filter(where seen!=?) from photos", (generation,)
        ).fetchone()
        blocked = missing > 0 and (missing == total or missing > max(5, total // 5))
        if not blocked:
            c.execute("delete from photos where seen!=? and missing=1", (generation,))
            c.execute("update photos set missing=1 where seen!=?", (generation,))
            c.execute(
                "delete from folders where seen!=? and not exists(select 1 from photos where missing=1)",
                (generation,),
            )
            c.commit()
        while not blocked and metadata(c):
            pass
    status = "review" if blocked else "ready"


def worker():
    global status
    while not STOP.is_set():
        try:
            scan()
            delay = int(os.environ.get("SCAN_SECONDS", "21600"))
        except OSError:
            status = "offline"
            delay = 120
        except (sqlite3.Error, ValueError, OverflowError, RuntimeError):
            status = "error"
            delay = 600
        STOP.wait(delay)
