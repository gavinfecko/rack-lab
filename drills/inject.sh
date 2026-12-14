#!/usr/bin/env bash
# Break a lab server on purpose, so there is something real to troubleshoot.
#
#   drills/inject.sh disk-full web01
#
# Find the fault with "tools/rackctl.py check" and "tools/rackctl.py alerts",
# then fix it by hand. The runbooks/ folder has the answer for each one.

set -eu

if [ $# -ne 2 ]; then
    echo "usage: $0 {disk-full|service-crash|nic-down|power-off} SERVER" >&2
    exit 64
fi
drill=$1
server=$2

cd "$(dirname "$0")/.."

case $drill in
    disk-full)
        # A runaway log file: 60 MB onto a 64 MB data disk.
        docker compose exec -T "$server" \
            dd if=/dev/zero of=/data/debug.log bs=1M count=60 status=none
        ;;
    service-crash)
        # SIGKILL instead of a clean stop, so systemd records the unit as failed.
        docker compose exec -T "$server" systemctl kill --signal=KILL nginx
        ;;
    nic-down)
        docker compose exec -T "$server" ip link set eth0 down
        ;;
    power-off)
        # "kill" is the power cord, not a clean shutdown.
        docker compose kill "$server"
        ;;
    *)
        echo "unknown drill: $drill" >&2
        exit 64
        ;;
esac

echo "Injected $drill on $server."
