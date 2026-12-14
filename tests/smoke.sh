#!/usr/bin/env bash
# End-to-end test against the running lab. Run "make up provision" first.
#
# Checks that the rack works, then breaks a server and checks that the
# health check notices, the site stays up, and the fix clears the fault.

set -eu
cd "$(dirname "$0")/.."

step() { printf '\n--- %s\n' "$1"; }
report=$(mktemp)

step "Both web servers answer through the load balancer"
pages=$(for _ in 1 2 3 4 5 6 7 8; do curl --silent --fail --max-time 5 localhost:8080; done)
echo "$pages" | sort | uniq -c
echo "$pages" | grep -q "Hello from web01"
echo "$pages" | grep -q "Hello from web02"

step "Every server passes its health check"
tools/rackctl.py check

step "A second Ansible run changes nothing"
recap=$(cd ansible && ansible-playbook site.yml | grep "changed=")
echo "$recap"
if echo "$recap" | grep -v -q "changed=0 "; then
    echo "playbook is not idempotent" >&2
    exit 1
fi

step "A full disk is detected"
drills/inject.sh disk-full web01
if tools/rackctl.py check > "$report"; then
    echo "health check passed with a full disk" >&2
    exit 1
fi
grep "disk /data" "$report"
grep -q "web01=FAIL" "$report"
grep -q "web02=OK" "$report"

step "Clearing the disk clears the fault"
tools/rackctl.py ssh web01 sudo rm /data/debug.log
tools/rackctl.py check > /dev/null

step "The site survives losing a web server"
drills/inject.sh service-crash web01
for _ in 1 2 3 4; do curl --silent --fail --max-time 5 localhost:8080; done
tools/rackctl.py check | grep "failed: nginx.service"
tools/rackctl.py ssh web01 sudo systemctl restart nginx
tools/rackctl.py check > /dev/null

printf '\nAll smoke tests passed.\n'
