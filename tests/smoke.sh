#!/usr/bin/env bash
# End-to-end test against the running lab. Run "make up provision" first.
#
# Checks that the rack works, then breaks a server and checks that the
# health check notices, the site stays up, and the fix clears the fault.

set -eu
cd "$(dirname "$0")/.."

step() { printf '\n--- %s\n' "$1"; }

# result_of SERVER CHECK prints OK, WARN or FAIL for one check on one server.
#
# The test looks at single checks instead of the overall result because the
# servers share the host's root disk and CPUs. A CI runner with a nearly full
# disk is a true warning, but it is not what is being tested here.
result_of() {
    tools/rackctl.py ssh "$1" sudo rack-healthcheck | grep -F "] $2 " | cut -c2-5 | tr -d ' '
}

# expect SERVER CHECK RESULT
expect() {
    local actual
    actual=$(result_of "$1" "$2")
    echo "$1: $2 is $actual"
    if [ "$actual" != "$3" ]; then
        echo "expected $3" >&2
        exit 1
    fi
}

step "Both web servers answer through the load balancer"
pages=$(for _ in 1 2 3 4 5 6 7 8; do curl --silent --fail --max-time 5 localhost:8080; done)
echo "$pages" | sort | uniq -c
echo "$pages" | grep -q "Hello from web01"
echo "$pages" | grep -q "Hello from web02"

step "Every server starts out healthy"
tools/rackctl.py check || true
for server in lb01 web01 web02; do
    expect "$server" "disk /data" OK
    expect "$server" "services" OK
    expect "$server" "nic eth0" OK
done

step "A second Ansible run changes nothing"
recap=$(cd ansible && ansible-playbook site.yml | grep "changed=")
echo "$recap"
if echo "$recap" | grep -v -q "changed=0 "; then
    echo "playbook is not idempotent" >&2
    exit 1
fi

step "A full disk is detected, on the right server only"
drills/inject.sh disk-full web01
expect web01 "disk /data" FAIL
expect web02 "disk /data" OK
# rackctl has to pass the failure on as its own exit code.
code=0
tools/rackctl.py check > /dev/null || code=$?
echo "rackctl check exited $code"
[ "$code" -eq 2 ]

step "Clearing the disk clears the fault"
tools/rackctl.py ssh web01 sudo rm /data/debug.log
expect web01 "disk /data" OK

step "The site survives losing a web server"
drills/inject.sh service-crash web01
for _ in 1 2 3 4; do curl --silent --fail --max-time 5 localhost:8080; done
expect web01 "services" FAIL

step "Restarting the service clears the fault"
tools/rackctl.py ssh web01 sudo systemctl restart nginx
expect web01 "services" OK

printf '\nAll smoke tests passed.\n'
