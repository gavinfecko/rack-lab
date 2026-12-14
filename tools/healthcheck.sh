#!/usr/bin/env bash
# rack-healthcheck: quick triage of one Linux server.
#
# Prints one line per check and exits 0 (all OK), 1 (warnings) or 2 (failures),
# the same convention Nagios plugins use. With --prom FILE it also writes the
# results as Prometheus metrics for node_exporter's textfile collector.
#
# Thresholds can be changed with environment variables, for example:
#   DISK_WARN=70 rack-healthcheck

set -u

DISK_WARN="${DISK_WARN:-80}"    # percent used
DISK_FAIL="${DISK_FAIL:-90}"
MEM_WARN="${MEM_WARN:-10}"      # percent of memory still available
LOAD_WARN="${LOAD_WARN:-2}"     # 1-minute load average per CPU
MOUNTS="${MOUNTS:-/ /data}"     # filesystems to check
NICS="${NICS:-eth0}"            # network ports that are supposed to have link

# The tests point these at a fake tree to simulate broken hardware.
PROC="${PROC:-/proc}"
SYS="${SYS:-/sys}"

worst=0      # highest severity seen so far, becomes the exit code
metrics=""   # Prometheus lines, collected as the checks run

# report LEVEL CHECK MESSAGE
report() {
    local level=$1 check=$2 message=$3 code
    printf '[%-4s] %-12s %s\n' "$level" "$check" "$message"
    case $level in
        OK)   code=0 ;;
        WARN) code=1 ;;
        FAIL) code=2 ;;
        *)    return ;;   # SKIP: the check could not run, nothing to record
    esac
    if [ "$code" -gt "$worst" ]; then
        worst=$code
    fi
    metrics="${metrics}rack_health_status{check=\"$check\"} $code"$'\n'
}

# grade_usage CHECK PERCENT_USED
grade_usage() {
    if [ "$2" -ge "$DISK_FAIL" ]; then
        report FAIL "$1" "$2% used (fail at $DISK_FAIL%)"
    elif [ "$2" -ge "$DISK_WARN" ]; then
        report WARN "$1" "$2% used (warn at $DISK_WARN%)"
    else
        report OK "$1" "$2% used"
    fi
}

check_disk() {
    local mount space inodes
    for mount in $MOUNTS; do
        if [ ! -d "$mount" ]; then
            report SKIP "disk $mount" "no such directory"
            continue
        fi
        space=$(df -P "$mount" | awk 'NR==2 {sub("%", "", $5); print $5}')
        grade_usage "disk $mount" "$space"

        # A filesystem with free space is still "full" once it runs out of
        # inodes, and plain df will not show it.
        inodes=$(df -Pi "$mount" | awk 'NR==2 {sub("%", "", $5); print $5}')
        case $inodes in
            '' | *[!0-9]*) ;;   # this filesystem does not count inodes
            *) grade_usage "inodes $mount" "$inodes" ;;
        esac
    done
}

check_memory() {
    local total available percent
    total=$(awk '/^MemTotal:/ {print $2}' "$PROC/meminfo")
    available=$(awk '/^MemAvailable:/ {print $2}' "$PROC/meminfo")
    percent=$((available * 100 / total))
    if [ "$percent" -lt "$MEM_WARN" ]; then
        report WARN memory "only $percent% available"
    else
        report OK memory "$percent% available"
    fi
}

check_load() {
    local load cpus
    load=$(cut -d' ' -f1 "$PROC/loadavg")
    cpus=$(grep -c '^processor' "$PROC/cpuinfo")
    # Load is a decimal and bash only does whole numbers, so awk compares.
    # (The awk variable cannot be called "load": gawk reserves that word.)
    if awk -v load1="$load" -v cpus="$cpus" -v limit="$LOAD_WARN" \
        'BEGIN { exit !(load1 > cpus * limit) }'; then
        report WARN load "$load on $cpus CPUs"
    else
        report OK load "$load on $cpus CPUs"
    fi
}

check_services() {
    local failed
    if ! command -v systemctl > /dev/null; then
        report SKIP services "systemctl not found"
        return
    fi
    failed=$(systemctl list-units --failed --no-legend --plain | awk '{print $1}' | xargs)
    if [ -n "$failed" ]; then
        report FAIL services "failed: $failed"
    else
        report OK services "no failed units"
    fi
}

check_nics() {
    local nic dir state errors
    for nic in $NICS; do
        dir="$SYS/class/net/$nic"
        if [ ! -d "$dir" ]; then
            report FAIL "nic $nic" "interface not found"
            continue
        fi
        state=$(cat "$dir/operstate")
        errors=$(($(cat "$dir/statistics/rx_errors") + $(cat "$dir/statistics/tx_errors")))
        if [ "$state" != up ]; then
            report FAIL "nic $nic" "link is $state"
        elif [ "$errors" -gt 0 ]; then
            report WARN "nic $nic" "link up, $errors rx/tx errors (suspect cable or optic)"
        else
            report OK "nic $nic" "link up, no errors"
        fi
    done
}

# ECC memory errors, as counted by the kernel's EDAC driver.
check_ecc() {
    local mc corrected=0 uncorrected=0
    if [ ! -d "$SYS/devices/system/edac/mc/mc0" ]; then
        report SKIP ecc "no EDAC memory controller (VM, or not ECC hardware)"
        return
    fi
    for mc in "$SYS"/devices/system/edac/mc/mc*; do
        corrected=$((corrected + $(cat "$mc/ce_count")))
        uncorrected=$((uncorrected + $(cat "$mc/ue_count")))
    done
    if [ "$uncorrected" -gt 0 ]; then
        report FAIL ecc "$uncorrected uncorrectable errors (replace the DIMM)"
    elif [ "$corrected" -gt 0 ]; then
        report WARN ecc "$corrected corrected errors (DIMM may be on its way out)"
    else
        report OK ecc "no memory errors"
    fi
}

check_smart() {
    local disk
    if ! command -v smartctl > /dev/null; then
        report SKIP smart "smartctl not installed"
        return
    fi
    for disk in $(smartctl --scan | awk '{print $1}'); do
        # SATA and NVMe drives say "PASSED", SAS drives say "Health Status: OK".
        if smartctl -H "$disk" | grep -Eq 'PASSED|Health Status: OK'; then
            report OK "smart $disk" "drive reports healthy"
        else
            report FAIL "smart $disk" "drive is failing its SMART self-check"
        fi
    done
}

prom_file=""
if [ "${1:-}" = "--prom" ]; then
    prom_file=${2:?--prom needs a file name}
fi

check_disk
check_memory
check_load
check_services
check_nics
check_ecc
check_smart

if [ -n "$prom_file" ]; then
    # Write to a temp file and rename it, so node_exporter never reads a
    # half-written file.
    {
        echo '# HELP rack_health_status Result of each health check: 0 ok, 1 warn, 2 fail.'
        echo '# TYPE rack_health_status gauge'
        printf '%s' "$metrics"
        echo '# HELP rack_health_last_run_seconds When the health check last ran (Unix time).'
        echo '# TYPE rack_health_last_run_seconds gauge'
        echo "rack_health_last_run_seconds $(date +%s)"
    } > "$prom_file.tmp"
    mv "$prom_file.tmp" "$prom_file"
fi

exit "$worst"
