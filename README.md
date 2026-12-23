<div align="center">

<img src="web/public/192.png" width="80" alt="">

# Lichtblick

**A private photo gallery for your FTPS library.**

![Python](https://img.shields.io/badge/Python-3.12-3776AB?logo=python&logoColor=white)
![FastAPI](https://img.shields.io/badge/FastAPI-009688?logo=fastapi&logoColor=white)
![React](https://img.shields.io/badge/React-20232A?logo=react&logoColor=61DAFB)
![TypeScript](https://img.shields.io/badge/TypeScript-3178C6?logo=typescript&logoColor=white)
![PWA](https://img.shields.io/badge/PWA-installable-5A0FC8?logo=pwa&logoColor=white)

</div>

Lichtblick lets you browse photos from your NAS on a phone or desktop. Originals stay on your NAS. The server keeps a searchable index and a bounded cache of thumbnails and previews.

- 📅 Browse by date, jump to a month, or explore the original folder structure.
- 🔎 Search by filename, folder, or date.
- 📱 Swipe through photos, pinch to zoom, and install the gallery on your home screen.
- 🔐 Sign in with a shared gallery password. NAS credentials stay on the server.

## How it works

FastAPI reads a remote folder over explicit FTPS, indexes metadata in SQLite, and uses libvips to generate WebP images on demand. The React app loads nearby thumbnails as you scroll and streams originals on request. The interface is in German.

## Development

Use [uv](https://docs.astral.sh/uv/) for Python dependencies and npm for the frontend.

```sh
uv sync --locked
uv run pytest
uv run ruff check .
cd web && npm ci && npm run build
```

## Photo source

Set `FTPS_HOST`, `FTPS_USER`, `FTPS_PASSWORD`, and `FTPS_ROOT` to connect a read-only photo folder. The client uses explicit FTPS on port 21 by default. Override the port with `FTPS_PORT`. Both control and data connections require TLS. Use `uv run ftps.py` to test the configured folder without displaying filenames.

Without remote settings, development uses a local `nas/` directory. Run `uv run demo.py` once to create sample photos in a fresh checkout. Keep credentials and the gallery password hash outside the repository.
