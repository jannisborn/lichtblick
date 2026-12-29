import hmac
import os
import secrets
import time
from contextlib import ExitStack, asynccontextmanager
from ipaddress import ip_address
from pathlib import Path
from threading import BoundedSemaphore, Lock, Thread
from typing import Annotated, Literal
from urllib.parse import quote

from fastapi import Depends, FastAPI, HTTPException, Query, Request, Response
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field

import library as lib
from password import digest

sessions = {}
auth_lock = Lock()
downloads = BoundedSemaphore(2)
secure = os.environ.get("PHOTO_DEV") != "1"
cookie = "__Host-fotos" if secure else "fotos"
lifetime = 30 * 86400


@asynccontextmanager
async def lifespan(app):
    if not os.getenv("PHOTO_PASSWORD"):
        raise RuntimeError("Run password.py and configure PHOTO_PASSWORD")
    lib.init()
    lib.STOP.clear()
    thread = Thread(target=lib.worker, daemon=True)
    thread.start()
    yield
    lib.STOP.set()
    thread.join(2)
    if lib.share is not lib.local:
        lib.share.close()


def protected(request: Request):
    if (
        request.url.path != "/api/login"
        and sessions.get(request.cookies.get(cookie), 0) < time.time()
    ):
        raise HTTPException(401)


app = FastAPI(
    lifespan=lifespan,
    docs_url=None,
    redoc_url=None,
    openapi_url=None,
    dependencies=[Depends(protected)],
)


@app.middleware("http")
async def privacy(request, call_next):
    response = await call_next(request)
    response.headers["Cache-Control"] = "private, no-store"
    response.headers["X-Content-Type-Options"] = "nosniff"
    return response


class Login(BaseModel):
    password: str = Field(max_length=512)


DAY = 86400


def authenticate(request, password):
    peer = request.client.host
    # Nginx overwrites this header on every proxied request. Uvicorn only
    # listens on loopback and has proxy_headers disabled.
    if peer == "127.0.0.1" and os.getenv("REQUIRE_FTPS") == "1":
        try:
            peer = str(ip_address(request.headers.get("x-real-ip", "")))
        except ValueError:
            raise HTTPException(503) from None
    configured = os.environ["PHOTO_PASSWORD"]
    client = hmac.digest(configured.encode(), peer.encode(), "sha256")
    now = int(time.time())
    cutoff = now - DAY
    with lib.db() as c:
        row = c.execute(
            "select previous,latest,blocked from login_failures where client=? and latest>?",
            (client, cutoff),
        ).fetchone()
        if row and row["blocked"]:
            raise HTTPException(
                429, headers={"Retry-After": str(row["latest"] - cutoff)}
            )
        salt, expected = configured.split(":")
        valid = secrets.compare_digest(expected, digest(password, salt))
        c.execute("delete from login_failures where latest<=?", (cutoff,))
        if valid:
            c.execute("delete from login_failures where client=?", (client,))
            return
        blocked = bool(row and row["previous"] and row["previous"] > cutoff)
        c.execute(
            "insert or replace into login_failures values(?,?,?,?)",
            (client, row["latest"] if row else None, now, blocked),
        )
    # Raise after committing the failed attempt. Blocked requests never extend it.
    if blocked:
        raise HTTPException(429, headers={"Retry-After": str(DAY)})
    raise HTTPException(401)


@app.post("/api/login")
def login(body: Login, request: Request, response: Response):
    with auth_lock:
        authenticate(request, body.password)
        token = secrets.token_urlsafe(32)
        if len(sessions) >= 32:
            sessions.pop(next(iter(sessions)))
        sessions[token] = time.time() + lifetime
        response.set_cookie(
            cookie,
            token,
            max_age=lifetime,
            httponly=True,
            secure=secure,
            samesite="strict",
        )
    return True


@app.post("/api/logout")
def logout(request: Request, response: Response):
    sessions.pop(request.cookies.get(cookie), None)
    response.delete_cookie(cookie, secure=secure, httponly=True, samesite="strict")
    return True


@app.get("/api/status")
def status():
    with lib.db() as c:
        return {
            "state": lib.status,
            "count": c.execute("select count(*) from photos where width>0").fetchone()[
                0
            ],
        }


@app.get("/api/photos")
def photos(
    q: str = Query("", max_length=150),
    folder: str | None = None,
    month: str = Query("", pattern=r"^(\d{4}(-\d{2})?)?$"),
    newest: bool = False,
    before: str = "",
    last: int = Query(0, ge=0, le=2**63 - 1),
):
    where = ["width>0"]
    params = []
    if folder is not None:
        if not q:
            where.append("folder=?")
            params.append(folder)
        elif folder:
            where.append("instr(path,?)=1")
            params.append(folder + "/")
        lib.priority = folder
    if month:
        where.append("taken>=? and taken<?")
        params.extend([month, month + "~"])
    if q:
        where.append("(instr(fold(path),?) or instr(taken,?))")
        params.extend([q.casefold(), q])
    if before:
        where.append("(taken,id)<(?,?)" if newest else "(taken,id)>(?,?)")
        params.extend([before, last])
    with lib.db() as c:
        c.create_function("fold", 1, str.casefold)
        rows = c.execute(
            "select id,path,taken,width,height,modified from photos where "
            + " and ".join(where)
            + (" order by taken desc,id desc" if newest else " order by taken,id")
            + " limit 61",
            params,
        ).fetchall()
        return {"items": [dict(r) for r in rows[:60]], "more": len(rows) > 60}


@app.get("/api/folders")
def folders(parent: str = "", after: str = ""):
    lib.priority = parent
    with lib.db() as c:
        rows = c.execute(
            "select path from folders where parent=? and path>? order by path limit 101",
            (parent, after),
        ).fetchall()
        return {"items": [r[0] for r in rows[:100]], "more": len(rows) > 100}


def lookup(photo_id):
    with lib.db() as c:
        row = (
            c.execute(
                "select * from photos where id=? and width>0", (photo_id,)
            ).fetchone()
            if 0 < photo_id < 2**63
            else None
        )
        if not row:
            raise HTTPException(404)
        return row


def image_resources():
    with ExitStack() as stack:
        yield stack


@app.get("/api/image/{photo_id}/{kind}")
def image(
    photo_id: int,
    kind: Literal["thumb", "preview", "original"],
    resources: Annotated[ExitStack, Depends(image_resources)],
):
    row = lookup(photo_id)
    try:
        if kind != "original":
            return Response(lib.render(row, kind == "thumb"), media_type="image/webp")
        if not downloads.acquire(False):
            raise HTTPException(429)
        # Request-scoped cleanup runs after streaming, including client disconnects.
        resources.callback(downloads.release)
        file = resources.enter_context(lib.share.original(row))
        name = quote(Path(row["path"]).name, safe="")
        return StreamingResponse(
            iter(lambda: file.read(65536), b""),
            media_type="application/octet-stream",
            headers={
                "Content-Disposition": f"attachment; filename*=UTF-8''{name}",
                "Content-Length": str(row["size"]),
            },
        )
    except lib.IMAGE_ERRORS:
        raise HTTPException(503, "Photo unavailable") from None
