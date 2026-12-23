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

## Server startup

On Linux with GNU Screen, cron and cgroup v1, the scripts in `deploy/` expect a root-owned checkout, a dedicated `lichtblick` user and group, and a private writable `/var/lib/lichtblick` directory. Run `./deploy/build.sh` as root to build the app. The supplied cron file targets `/root/lichtblick`. For this path, the launcher uses a private Linux mount namespace to expose only the checkout under `/root` to the service. Other paths must be accessible to the service user and require updating the cron file.

Create the configuration with `.venv/bin/python password.py --init /etc/lichtblick/.secrets.txt` in a private directory. Keep the generated gallery hash and fill in the FTPS fields as literal, unquoted values. Use separate passwords. Run `./deploy/screen.sh setup` as root to provision the service account, state directory and permissions.

Run `./deploy/screen.sh check`, then `./deploy/screen.sh start` and `./deploy/verify.sh`. Install `deploy/lichtblick.cron` as `/etc/cron.d/lichtblick` (0644) for automatic recovery. Use `stop` to pause recovery until the next manual `start`. Serve the static files and loopback API over HTTPS using `deploy/nginx.conf` as a template.

For interactive control, stop the managed session with `./deploy/screen.sh stop`, open `screen -S lichtblick` as root and run `./deploy/screen.sh run` inside it. The worker runs as the service user. Ctrl+C stops it and leaves the shell open. Run the same command again to restart it. Cron recovery stays paused until `./deploy/screen.sh start`.

## Login protection

Use the supplied Nginx configuration to overwrite `X-Real-IP` with `$remote_addr` before starting the production backend. Keep the backend bound to loopback. Three incorrect passwords from the same IP in a rolling 24-hour window block further logins for 24 hours. Successful authentication clears earlier failures. Active sessions are unaffected. SQLite stores keyed identifiers instead of raw addresses. Run `./deploy/screen.sh unlock` on the host to clear all blocks and counters.

Run `.venv/bin/python password.py --change` as root and restart the backend to rotate the gallery password. Rotation resets login counters and invalidates sessions. Use a unique passphrase because clients on different IPs have separate limits.
