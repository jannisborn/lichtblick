#!/bin/sh
# Read-only post-launch checks. Run as root on the VPS.
set -eu
systemctl is-active lichtblick
test "$(curl --retry 5 --retry-connrefused -s -o /dev/null -w '%{http_code}' http://127.0.0.1:8765/api/status)" = 401
systemctl show lichtblick -p MemoryCurrent -p MemoryLimit -p CPUUsageNSec -p NRestarts
group=$(systemctl show lichtblick -p ControlGroup --value)
for f in "/sys/fs/cgroup/memory$group/memory.max_usage_in_bytes" "/sys/fs/cgroup$group/memory.peak"; do
    if test -r "$f"; then
        peak=$(cat "$f")
        echo "Peak charged memory $peak bytes"
        test "$peak" -le 250000000
    fi
done
# Reserve 720 MB for both SQLite files, journals and bounded scratch space.
du -LB1 -s /var/lib/lichtblick
size=$(du -B1 -sc /opt/lichtblick /var/www/lichtblick /etc/lichtblick | tail -1 | cut -f1)
echo "Installed files excluding state: $size bytes"
test "$size" -le 250000000
