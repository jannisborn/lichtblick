#!/bin/sh
# Read-only post-launch checks. Run as root on the VPS.
set -eu
cd -P "$(dirname "$0")/.."
test "$(curl --retry 5 --retry-connrefused -s -o /dev/null -w '%{http_code}' http://127.0.0.1:8765/api/status)" = 401
./deploy/screen.sh status
peak=$(cat /sys/fs/cgroup/memory/lichtblick/memory.max_usage_in_bytes)
echo "Peak charged memory $peak bytes"
test "$peak" -le 250000000
# Reserve 720 MB for both SQLite files, journals and bounded scratch space.
du -LB1 -s /var/lib/lichtblick
size=$(du -B1 -sc "$PWD" /var/www/lichtblick /etc/lichtblick | tail -1 | cut -f1)
echo "Installed files excluding state: $size bytes"
test "$size" -le 250000000
