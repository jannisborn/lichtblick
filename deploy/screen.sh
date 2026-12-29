#!/bin/bash
# Run as root. The detached session and its only worker run as lichtblick.
set -eu
cd -P "$(dirname "$0")/.."
umask 077
ulimit -c 0
export PATH=/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin
export PHOTO_STATE=/var/lib/lichtblick PYTHONDONTWRITEBYTECODE=1 MALLOC_ARENA_MAX=2
export HOME=$PHOTO_STATE USER=lichtblick LOGNAME=lichtblick
unset STY
user=(setpriv --reuid=lichtblick --regid=lichtblick --init-groups --no-new-privs)
screen_user=("${user[@]}" screen)
running() { "${screen_user[@]}" -ls | grep -q '[.]lichtblick[[:space:]]'; }

worker_active() {
    "${user[@]}" flock -n -E 42 "$PHOTO_STATE/worker.lock" true && return 1
    test "$?" -eq 42
}

# Keep absolute venv paths valid without granting access to root's home.
with_checkout() {
    if [[ $PWD == /root/lichtblick ]]; then
        exec unshare --mount --propagation private bash -ec '
            mount -n -t tmpfs -o mode=0711,size=1m tmpfs /root
            mkdir -m 755 /root/lichtblick
            mount -n --no-canonicalize --bind /proc/self/cwd /root/lichtblick
            cd -P /root/lichtblick
            exec "$@"
        ' bash "$@"
    fi
    exec "$@"
}

case ${1:-} in
    setup)
        id lichtblick >/dev/null 2>&1 || useradd --system --user-group \
            --home-dir "$PHOTO_STATE" --shell /usr/sbin/nologin lichtblick
        install -d -o lichtblick -g lichtblick -m 700 "$PHOTO_STATE"
        install -d -o root -g lichtblick -m 750 /etc/lichtblick
        secrets=/etc/lichtblick/.secrets.txt
        if [[ ! -f $secrets ]]; then
            echo "Create settings with .venv/bin/python password.py --init $secrets" >&2
            exit 1
        fi
        chown root:lichtblick "$secrets"
        chmod 640 "$secrets"
        exit 0 ;;
    check|unlock) with_checkout "${user[@]}" .venv/bin/python run.py "$1" ;;
    status)
        if running; then
            exec "${screen_user[@]}" -ls
        fi
        if worker_active; then
            echo "Foreground worker running"
            exit 0
        fi
        echo "Backend stopped"
        exit 1 ;;
    stop)
        touch /etc/lichtblick/paused
        if running; then
            exec "${screen_user[@]}" -S lichtblick -X quit
        fi
        if worker_active; then
            echo "Stop the foreground worker with Ctrl+C in its terminal" >&2
            exit 1
        fi
        exit 0 ;;
    ensure) test ! -e /etc/lichtblick/paused && ! running || exit 0 ;;
    run)
        if running; then
            echo "Stop the managed session first with $0 stop" >&2
            exit 1
        fi
        touch /etc/lichtblick/paused ;;
    start)
        if worker_active && ! running; then
            echo "Stop the foreground worker with Ctrl+C first" >&2
            exit 1
        fi
        rm -f /etc/lichtblick/paused
        running && exit 0 ;;
    *) echo "Usage: $0 setup|check|unlock|start|run|status|stop|ensure" >&2; exit 2 ;;
esac

# Dedicated cgroup v1 limits on the deployment host. Fail closed if unavailable.
memory=/sys/fs/cgroup/memory/lichtblick
cpu=/sys/fs/cgroup/cpu,cpuacct/lichtblick
mkdir -p "$memory" "$cpu"
echo 246415360 > "$memory/memory.limit_in_bytes"
echo "$(( $(cat "$cpu/cpu.cfs_period_us") * 45 / 100 ))" > "$cpu/cpu.cfs_quota_us"
echo $$ > "$memory/cgroup.procs"
echo $$ > "$cpu/cgroup.procs"
worker=(flock -n -F "$PHOTO_STATE/worker.lock" nice -n 10 .venv/bin/python run.py serve)
if [[ $1 == run ]]; then
    with_checkout "${user[@]}" "${worker[@]}"
fi
with_checkout "${screen_user[@]}" -dmS lichtblick -c /dev/null "${worker[@]}"
