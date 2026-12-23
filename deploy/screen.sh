#!/bin/bash
# Run as root. The detached session and its only worker run as lichtblick.
set -eu
cd /opt/lichtblick
umask 077
ulimit -c 0
export PATH=/usr/local/bin:/usr/bin:/bin
export PHOTO_STATE=/var/lib/lichtblick PYTHONDONTWRITEBYTECODE=1 MALLOC_ARENA_MAX=2
export HOME=$PHOTO_STATE USER=lichtblick LOGNAME=lichtblick
unset STY
user=(setpriv --reuid=lichtblick --regid=lichtblick --init-groups --no-new-privs)
screen_user=("${user[@]}" screen)
running() { "${screen_user[@]}" -ls | grep -q '[.]lichtblick[[:space:]]'; }

case ${1:-} in
    check) exec "${user[@]}" .venv/bin/python run.py check ;;
    status) "${screen_user[@]}" -ls; exit ;;
    stop)
        touch /etc/lichtblick/paused
        running || exit 0
        exec "${screen_user[@]}" -S lichtblick -X quit ;;
    ensure) test ! -e /etc/lichtblick/paused && ! running || exit 0 ;;
    start) rm -f /etc/lichtblick/paused; running && exit 0 ;;
    *) echo "Usage: $0 check|start|status|stop|ensure" >&2; exit 2 ;;
esac

# Dedicated cgroup v1 limits on the deployment host. Fail closed if unavailable.
memory=/sys/fs/cgroup/memory/lichtblick
cpu=/sys/fs/cgroup/cpu,cpuacct/lichtblick
mkdir -p "$memory" "$cpu"
echo 246415360 > "$memory/memory.limit_in_bytes"
echo "$(( $(cat "$cpu/cpu.cfs_period_us") * 45 / 100 ))" > "$cpu/cpu.cfs_quota_us"
echo $$ > "$memory/cgroup.procs"
echo $$ > "$cpu/cgroup.procs"
exec "${screen_user[@]}" -dmS lichtblick -c /dev/null \
    flock -n -F "$PHOTO_STATE/worker.lock" nice -n 10 .venv/bin/python run.py serve
