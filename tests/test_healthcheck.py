"""Tests for tools/healthcheck.sh.

The script reads hardware state from /proc and /sys. Each test builds a small
fake copy of those trees describing a healthy server, breaks one thing, and
checks the script notices.
"""

import os
import subprocess
from pathlib import Path

import pytest

SCRIPT = Path(__file__).resolve().parent.parent / "tools" / "healthcheck.sh"

GIB = 1024 * 1024  # /proc/meminfo counts in kB


@pytest.fixture
def server(tmp_path):
    """A healthy 4-CPU, 16 GiB server with one network port and ECC memory."""
    proc = tmp_path / "proc"
    proc.mkdir()
    (proc / "meminfo").write_text(f"MemTotal: {16 * GIB} kB\nMemAvailable: {12 * GIB} kB\n")
    (proc / "loadavg").write_text("0.42 0.30 0.25 1/180 4242\n")
    (proc / "cpuinfo").write_text("processor\t: 0\n" * 4)

    nic = tmp_path / "sys/class/net/eth0"
    (nic / "statistics").mkdir(parents=True)
    (nic / "operstate").write_text("up\n")
    (nic / "statistics/rx_errors").write_text("0\n")
    (nic / "statistics/tx_errors").write_text("0\n")

    dimms = tmp_path / "sys/devices/system/edac/mc/mc0"
    dimms.mkdir(parents=True)
    (dimms / "ce_count").write_text("0\n")
    (dimms / "ue_count").write_text("0\n")

    (tmp_path / "bin").mkdir()
    return tmp_path


def run(server, *args, **env):
    """Run the health check against the fake server. Returns (exit code, output)."""
    environment = {
        **os.environ,
        "PROC": str(server / "proc"),
        "SYS": str(server / "sys"),
        "PATH": f"{server / 'bin'}:{os.environ['PATH']}",
        **env,
    }
    result = subprocess.run(
        ["bash", str(SCRIPT), *args], capture_output=True, text=True, env=environment
    )
    return result.returncode, result.stdout


def line_for(output, check):
    """The output line for one check, e.g. line_for(output, "memory")."""
    matches = [line for line in output.splitlines() if line[7:].startswith(check)]
    assert len(matches) == 1, f"expected one line for {check!r} in:\n{output}"
    return matches[0]


def fake_command(server, name, script):
    """Put a stand-in for a system command first on the PATH."""
    path = server / "bin" / name
    path.write_text("#!/bin/sh\n" + script)
    path.chmod(0o755)


def test_healthy_server_reports_ok(server):
    _, output = run(server)
    assert line_for(output, "memory").startswith("[OK  ]")
    assert line_for(output, "load").startswith("[OK  ]")
    assert line_for(output, "nic eth0").startswith("[OK  ]")
    assert line_for(output, "ecc").startswith("[OK  ]")


def test_low_memory_is_a_warning(server):
    (server / "proc/meminfo").write_text(f"MemTotal: {16 * GIB} kB\nMemAvailable: {1 * GIB} kB\n")
    code, output = run(server)
    assert line_for(output, "memory") == "[WARN] memory       only 6% available"
    assert code >= 1


def test_high_load_is_a_warning(server):
    # 9.5 on 4 CPUs is over the default limit of 2 per CPU.
    (server / "proc/loadavg").write_text("9.50 4.00 2.00 3/180 4242\n")
    _, output = run(server)
    assert line_for(output, "load") == "[WARN] load         9.50 on 4 CPUs"


def test_load_is_judged_per_cpu(server):
    # The same 9.5 is fine on a 16-CPU box.
    (server / "proc/loadavg").write_text("9.50 4.00 2.00 3/180 4242\n")
    (server / "proc/cpuinfo").write_text("processor\t: 0\n" * 16)
    _, output = run(server)
    assert line_for(output, "load").startswith("[OK  ]")


def test_link_down_is_a_failure(server):
    (server / "sys/class/net/eth0/operstate").write_text("down\n")
    code, output = run(server)
    assert line_for(output, "nic eth0") == "[FAIL] nic eth0     link is down"
    assert code == 2


def test_missing_interface_is_a_failure(server):
    code, output = run(server, NICS="eth0 eth1")
    assert line_for(output, "nic eth0").startswith("[OK  ]")
    assert line_for(output, "nic eth1") == "[FAIL] nic eth1     interface not found"
    assert code == 2


def test_interface_errors_are_a_warning(server):
    (server / "sys/class/net/eth0/statistics/rx_errors").write_text("37\n")
    (server / "sys/class/net/eth0/statistics/tx_errors").write_text("5\n")
    _, output = run(server)
    assert line_for(output, "nic eth0").startswith("[WARN]")
    assert "42 rx/tx errors" in output


def test_corrected_memory_errors_are_a_warning(server):
    (server / "sys/devices/system/edac/mc/mc0/ce_count").write_text("3\n")
    _, output = run(server)
    assert line_for(output, "ecc").startswith("[WARN]")
    assert "3 corrected errors" in output


def test_uncorrectable_memory_errors_are_a_failure(server):
    (server / "sys/devices/system/edac/mc/mc0/ue_count").write_text("1\n")
    code, output = run(server)
    assert line_for(output, "ecc").startswith("[FAIL]")
    assert code == 2


def test_memory_errors_are_added_up_across_controllers(server):
    second = server / "sys/devices/system/edac/mc/mc1"
    second.mkdir()
    (second / "ce_count").write_text("2\n")
    (second / "ue_count").write_text("0\n")
    (server / "sys/devices/system/edac/mc/mc0/ce_count").write_text("3\n")
    _, output = run(server)
    assert "5 corrected errors" in output


def test_ecc_is_skipped_without_an_edac_driver(server):
    (server / "sys/devices/system/edac/mc/mc0/ce_count").unlink()
    (server / "sys/devices/system/edac/mc/mc0/ue_count").unlink()
    (server / "sys/devices/system/edac/mc/mc0").rmdir()
    _, output = run(server)
    assert line_for(output, "ecc").startswith("[SKIP]")


def test_failed_systemd_unit_is_a_failure(server):
    fake_command(server, "systemctl", 'echo "nginx.service loaded failed failed A web server"\n')
    code, output = run(server)
    assert line_for(output, "services") == "[FAIL] services     failed: nginx.service"
    assert code == 2


def test_no_failed_units_is_ok(server):
    fake_command(server, "systemctl", "exit 0\n")
    _, output = run(server)
    assert line_for(output, "services").startswith("[OK  ]")


SMARTCTL = """
case "$1" in
    --scan) echo "/dev/sda -d scsi # /dev/sda, SCSI device"
            echo "/dev/sdb -d scsi # /dev/sdb, SCSI device" ;;
    -H)     if [ "$2" = /dev/sdb ]; then
                echo "SMART overall-health self-assessment test result: FAILED!"
            else
                echo "SMART overall-health self-assessment test result: PASSED"
            fi ;;
esac
"""


def test_failing_drive_is_singled_out(server):
    fake_command(server, "smartctl", SMARTCTL)
    code, output = run(server)
    assert line_for(output, "smart /dev/sda").startswith("[OK  ]")
    assert line_for(output, "smart /dev/sdb").startswith("[FAIL]")
    assert code == 2


def test_full_disk_is_a_failure(server):
    # Any real directory is "full" if the limit is 0% used.
    code, output = run(server, MOUNTS=str(server), DISK_FAIL="0")
    assert line_for(output, f"disk {server}").startswith("[FAIL]")
    assert code == 2


def test_missing_mount_is_skipped(server):
    _, output = run(server, MOUNTS="/no/such/mount")
    assert line_for(output, "disk /no/such/mount").startswith("[SKIP]")


def test_metrics_file_matches_the_report(server):
    (server / "sys/class/net/eth0/operstate").write_text("down\n")
    metrics = server / "rack_health.prom"
    run(server, "--prom", str(metrics))
    text = metrics.read_text()
    assert 'rack_health_status{check="nic eth0"} 2\n' in text
    assert 'rack_health_status{check="memory"} 0\n' in text
    assert "rack_health_last_run_seconds " in text
    # Skipped checks have no result, so they must not appear as a metric.
    assert "smart" not in text
    assert not Path(f"{metrics}.tmp").exists()
