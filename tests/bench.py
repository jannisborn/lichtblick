"""Measure one real uvicorn process, excluding the load driver and simulated NAS."""

import os
import subprocess
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack
from pathlib import Path
from tempfile import TemporaryDirectory

import httpx
import psutil
from PIL import Image

from password import digest
from tests.ftps_fixture import server_fixture

with TemporaryDirectory() as d, ExitStack() as stack:
    root = Path(d)
    state = root / ".state"
    photos = root / "photos"
    photos.mkdir()
    original = photos / "0.jpg"
    Image.effect_noise((4000, 3000), 70).convert("RGB").save(original, quality=90)
    for i in range(1, 120):
        os.link(original, photos / f"{i}.jpg")
    ftps, commands = stack.enter_context(server_fixture(root, photos))
    env = dict(
        os.environ,
        PHOTO_PASSWORD="ab:" + digest("test", "ab"),
        PHOTO_DEV="1",
        **ftps,
        PHOTO_STATE=str(state),
    )
    with subprocess.Popen(
        [
            sys.executable,
            "-m",
            "uvicorn",
            "app:app",
            "--port",
            "18765",
            "--no-access-log",
        ],
        env=env,
    ) as proc:
        p = psutil.Process(proc.pid)
        peaks = [0, 0]

        def sample():
            while proc.poll() is None:
                try:
                    peaks[0] = max(peaks[0], p.memory_info().rss)
                    peaks[1] = max(
                        peaks[1], sum(f.stat().st_size for f in state.glob("*"))
                    )
                except (FileNotFoundError, psutil.NoSuchProcess):
                    pass
                time.sleep(0.01)

        threading.Thread(target=sample, daemon=True).start()
        try:
            with httpx.Client(
                base_url="http://127.0.0.1:18765/api/", timeout=60
            ) as client:
                for _ in range(600):
                    try:
                        client.post(
                            "login", json={"password": "test"}
                        ).raise_for_status()
                        break
                    except httpx.ConnectError:
                        time.sleep(0.05)
                for _ in range(600):
                    if client.get("status").json()["count"] == 120:
                        break
                    time.sleep(0.05)
                else:
                    raise RuntimeError("index incomplete")

                def get(path):
                    with client.stream("GET", path) as r:
                        r.raise_for_status()
                        return sum(map(len, r.iter_bytes()))

                start = time.monotonic()
                with ThreadPoolExecutor(12) as pool:
                    sizes = list(
                        pool.map(
                            get,
                            ["image/1/preview"] * 12
                            + [f"image/{i}/thumb" for i in range(1, 121)]
                            + [f"image/{i}/preview" for i in range(2, 10)]
                            + ["image/1/original"] * 2,
                        )
                    )
                assert sizes[-1] == original.stat().st_size
                print(
                    "143 requests / seconds",
                    round(time.monotonic() - start, 2),
                    "CPU",
                    p.cpu_times()[:2],
                    "peak RSS/state bytes",
                    peaks,
                    "logins",
                    commands.count("USER"),
                    "preview bytes",
                    sizes[0],
                    flush=True,
                )
                assert peaks[0] <= 250_000_000
        finally:
            proc.terminate()
