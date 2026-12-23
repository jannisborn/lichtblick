"""Local demo share. Production uses FTPS exclusively."""

import os
from contextlib import contextmanager
from pathlib import Path

ROOT = Path(os.environ.get("PHOTO_ROOT", "nas")).absolute()


@contextmanager
def directory(relative):
    flags = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW
    fd = os.open(ROOT, flags)
    try:
        if relative:
            for part in relative.split("/"):
                if part in ("", ".", ".."):
                    raise ValueError
                nxt = os.open(part, flags, dir_fd=fd)
                os.close(fd)
                fd = nxt
        yield fd
    finally:
        os.close(fd)


def original(row):
    with directory(row["folder"]) as fd:
        name = Path(row["path"]).name
        f = os.fdopen(
            os.open(name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=fd),
            "rb",
            buffering=0,
        )
    st = os.fstat(f.fileno())
    if (st.st_size, st.st_mtime_ns) != (row["size"], row["modified"]):
        f.close()
        raise OSError("source changed")
    return f


def entries(folder):
    with directory(folder) as fd, os.scandir(fd) as files:
        for entry in files:
            if entry.is_dir(follow_symlinks=False):
                yield entry.name, None, None
            elif entry.is_file(follow_symlinks=False):
                stat = entry.stat(follow_symlinks=False)
                yield entry.name, stat.st_size, stat.st_mtime_ns


def marker():
    with (
        directory("") as fd,
        os.fdopen(
            os.open(".gallery-id", os.O_RDONLY | os.O_NOFOLLOW, dir_fd=fd), "rb"
        ) as f,
    ):
        if f.read(128).strip() != os.environ.get("PHOTO_ID", "local").encode():
            raise OSError("wrong share")
