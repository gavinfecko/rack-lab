#!/usr/bin/env python3
"""rackctl: a small command-line tool for the lab rack.

Everything it knows comes from rack.yml.

    rackctl list         every device in the rack
    rackctl elevation    draw the rack, top to bottom
    rackctl validate     catch inventory mistakes before they reach a server
    rackctl ping         is sshd answering on each server?
    rackctl check        run the health check on every server
    rackctl alerts       alerts firing in Prometheus right now
    rackctl ssh web01    open a shell on a server (or run one command there)
"""

import argparse
import json
import os
import socket
import subprocess
import sys
import urllib.request
from pathlib import Path

import yaml

REPO = Path(__file__).resolve().parent.parent
RACK_FILE = REPO / "rack.yml"
SSH_KEY = REPO / ".lab" / "id_ed25519"
PROMETHEUS = "http://127.0.0.1:9090"


def load_rack(path=RACK_FILE):
    with open(path) as f:
        return yaml.safe_load(f)


def servers(rack):
    return [d for d in rack["devices"] if d["kind"] == "server"]


def units_of(device):
    """The rack units a device occupies, e.g. unit 2 with height 2 is [2, 3]."""
    return list(range(device["unit"], device["unit"] + device["height_u"]))


def validate(rack):
    """Return a list of problems with the inventory. Empty means it is fine."""
    problems = []
    devices = rack["devices"]

    # Things that must be unique across the rack.
    for field in ("name", "serial", "ip", "ssh_port"):
        seen = {}
        for device in devices:
            value = device.get(field)
            if value is None:
                continue
            if value in seen:
                problems.append(
                    f"{field} {value} is used by both {seen[value]} and {device['name']}"
                )
            seen[value] = device["name"]

    # Every device has to fit in the rack, and no two can share a unit.
    occupied = {}
    for device in devices:
        for unit in units_of(device):
            if unit < 1 or unit > rack["rack"]["height_u"]:
                problems.append(f"{device['name']} does not fit: U{unit} is outside the rack")
            elif unit in occupied:
                problems.append(f"U{unit} is claimed by both {occupied[unit]} and {device['name']}")
            else:
                occupied[unit] = device["name"]

    return problems


def elevation(rack):
    """Draw the rack as text, highest unit first, the way you see it standing in front."""
    labels = {}
    for device in rack["devices"]:
        for unit in units_of(device):
            labels[unit] = f"{device['name']} ({device.get('role', device['kind'])})"

    border = "+-----+" + "-" * 24 + "+"
    lines = [f"{rack['rack']['name']} ({rack['rack']['site']})", border]
    for unit in range(rack["rack"]["height_u"], 0, -1):
        lines.append(f"| U{unit:<2} | {labels.get(unit, ''):<22} |")
    lines.append(border)
    return lines


def ssh_address(server):
    """Where to reach a server's sshd.

    In the lab each server's port 22 is forwarded to its own port on
    localhost. A real server is reached on its own IP, port 22.
    """
    if "ssh_port" in server:
        return "127.0.0.1", server["ssh_port"]
    return server["ip"], 22


def ssh_command(server, remote_command=None):
    host, port = ssh_address(server)
    command = [
        "ssh", "-i", str(SSH_KEY), "-p", str(port),
        "-o", "BatchMode=yes",
        "-o", "ConnectTimeout=5",
        # Lab servers get new host keys on every rebuild, so don't remember them.
        "-o", "StrictHostKeyChecking=no",
        "-o", "UserKnownHostsFile=/dev/null",
        "-o", "LogLevel=ERROR",
        f"ops@{host}",
    ]
    if remote_command:
        command.append(remote_command)
    return command


def sshd_answers(server):
    """True if the server sends an SSH banner.

    Opening the port is not enough: Docker's port forwarder can accept the
    connection even when the server behind it has stopped answering. A live
    sshd always speaks first, with a line starting "SSH-".
    """
    try:
        with socket.create_connection(ssh_address(server), timeout=3) as conn:
            conn.settimeout(3)
            return conn.recv(4).startswith(b"SSH-")
    except OSError:
        return False


def cmd_list(rack, args):
    print(f"{'NAME':<8}{'KIND':<11}{'ROLE':<6}{'UNIT':<6}{'SERIAL':<14}IP")
    for d in sorted(rack["devices"], key=lambda d: -d["unit"]):
        print(
            f"{d['name']:<8}{d['kind']:<11}{d.get('role', '-'):<6}"
            f"U{d['unit']:<5}{d['serial']:<14}{d.get('ip', '-')}"
        )
    return 0


def cmd_elevation(rack, args):
    print("\n".join(elevation(rack)))
    return 0


def cmd_validate(rack, args):
    problems = validate(rack)
    for problem in problems:
        print(f"ERROR: {problem}")
    if not problems:
        print(f"rack.yml is consistent ({len(rack['devices'])} devices)")
    return 1 if problems else 0


def cmd_ping(rack, args):
    down = 0
    for server in servers(rack):
        if sshd_answers(server):
            print(f"{server['name']:<8} up")
        else:
            print(f"{server['name']:<8} NO ANSWER  (U{server['unit']}, serial {server['serial']})")
            down += 1
    return 1 if down else 0


def cmd_check(rack, args):
    worst = 0
    summary = []
    for server in servers(rack):
        print(f"== {server['name']} (U{server['unit']}, serial {server['serial']})")
        result = subprocess.run(
            ssh_command(server, "sudo rack-healthcheck"), capture_output=True, text=True
        )
        if result.returncode in (0, 1, 2):
            print(result.stdout, end="")
            status = ("OK", "WARN", "FAIL")[result.returncode]
            code = result.returncode
        else:
            # ssh itself failed (exit 255), or the script is missing.
            print(f"could not run the health check: {result.stderr.strip() or 'no output'}")
            status, code = "UNREACHABLE", 2
        summary.append(f"{server['name']}={status}")
        worst = max(worst, code)
        print()
    print("Summary: " + "  ".join(summary))
    return worst


def cmd_alerts(rack, args):
    with urllib.request.urlopen(f"{PROMETHEUS}/api/v1/alerts", timeout=5) as response:
        alerts = json.load(response)["data"]["alerts"]
    firing = [a for a in alerts if a["state"] == "firing"]
    for alert in firing:
        print(f"{alert['labels']['alertname']:<18} {alert['annotations']['summary']}")
        print(f"{'':<18} runbook: {alert['annotations']['runbook']}")
    if not firing:
        print("no alerts firing")
    return 1 if firing else 0


def cmd_ssh(rack, args):
    for server in servers(rack):
        if server["name"] == args.server:
            os.execvp("ssh", ssh_command(server, " ".join(args.remote_command)))
    print(f"no server called {args.server} in rack.yml")
    return 1


def main():
    parser = argparse.ArgumentParser(description="Tools for the lab rack described in rack.yml.")
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("list", help="every device in the rack").set_defaults(run=cmd_list)
    commands.add_parser("elevation", help="draw the rack").set_defaults(run=cmd_elevation)
    commands.add_parser("validate", help="check rack.yml for mistakes").set_defaults(run=cmd_validate)
    commands.add_parser("ping", help="is sshd answering on each server?").set_defaults(run=cmd_ping)
    commands.add_parser("check", help="run the health check everywhere").set_defaults(run=cmd_check)
    commands.add_parser("alerts", help="alerts firing in Prometheus").set_defaults(run=cmd_alerts)
    ssh = commands.add_parser("ssh", help="open a shell on a server, or run a command there")
    ssh.add_argument("server")
    ssh.add_argument("remote_command", nargs=argparse.REMAINDER)
    ssh.set_defaults(run=cmd_ssh)

    args = parser.parse_args()
    sys.exit(args.run(load_rack(), args))


if __name__ == "__main__":
    main()
