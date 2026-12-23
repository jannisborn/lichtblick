#!/bin/bash
# Run from the checkout on the Linux host. Keep build dependencies temporary.
set -euo pipefail
cd "$(dirname "$0")/.."
umask 022
export UV_PYTHON_INSTALL_DIR="$PWD/.python"
uv python install --no-bin --no-cache 3.12
uv sync --locked --no-dev --no-cache --managed-python --python 3.12
.venv/bin/python -c 'import app, sqlite3; assert sqlite3.sqlite_version_info >= (3,30)'

build=$(mktemp -d)
trap 'rm -rf -- "$build"' EXIT
git archive HEAD web | tar -x -C "$build"
export npm_config_cache="$build/npm-cache"
nice -n 10 uv run --no-project --no-cache --python "$PWD/.venv/bin/python" \
    --with nodejs-wheel==24.19.0 sh -ec '
        cd "$1/web"
        npm ci --ignore-scripts --no-audit --no-fund
        npm run build
    ' sh "$build"
install -d -m 755 /var/www/lichtblick
cp -R "$build/web/dist/." /var/www/lichtblick/
