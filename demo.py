"""Generate a private, synthetic demo share once."""

import os
from datetime import datetime, timedelta
from pathlib import Path

from PIL import Image, ImageDraw

root = Path("nas")
root.mkdir()
(root / ".gallery-id").write_text("local")
for i in range(145):
    d = datetime(2026, 9, 25) - timedelta(days=(i // 9) * 3, hours=i % 9)
    p = root / ("Alpen/Herbst" if i % 2 else "Am See") / f"Bild {i:03}.jpg"
    p.parent.mkdir(parents=True, exist_ok=True)
    sky, ridge, ground, sun = [
        ("#a2c2d4", "#55758b", "#25454b", "#fff2cc"),
        ("#efb98e", "#b56d60", "#663b4a", "#ffe8a6"),
        ("#ecdac0", "#899688", "#325c53", "#fff6d8"),
        ("#a4a8cc", "#655d8b", "#33395f", "#ffdbbf"),
    ][i % 4]
    im = Image.new("RGB", (2400, 1600) if i % 3 else (1600, 2400), sky)
    draw = ImageDraw.Draw(im)
    x, y = 420 + i * 157 % 750, 400 + i * 87 % 440
    draw.ellipse((x - 180, y - 180, x + 180, y + 180), fill=sun)
    for j, color in enumerate([ridge, ground]):
        draw.polygon(
            [(0, 2400)]
            + [
                (k * 300, 800 + j * 425 + (i * 79 + k * 213 + i * k * 23) % 490)
                for k in range(9)
            ]
            + [(2400, 2400)],
            fill=color,
        )
    im.save(p, quality=88)
    os.utime(p, (d.timestamp(), d.timestamp()))
