#!/usr/bin/env python3
"""Ansible dynamic inventory, built from rack.yml.

Ansible runs this script with --list and reads JSON from its output. Each
server goes into a group named after its role, and its position in the rack
comes along as host variables for the playbook to use.
"""

import json
from pathlib import Path

import yaml

rack_file = Path(__file__).resolve().parent.parent / "rack.yml"
rack = yaml.safe_load(rack_file.read_text())

inventory = {"_meta": {"hostvars": {}}}
for device in rack["devices"]:
    if device["kind"] != "server":
        continue
    group = inventory.setdefault(device["role"], {"hosts": []})
    group["hosts"].append(device["name"])
    inventory["_meta"]["hostvars"][device["name"]] = {
        # Lab only: each server's sshd is forwarded to a port on localhost.
        "ansible_host": "127.0.0.1",
        "ansible_port": device["ssh_port"],
        "rack_name": rack["rack"]["name"],
        "rack_unit": device["unit"],
        "rack_ip": device["ip"],
        "rack_serial": device["serial"],
    }

print(json.dumps(inventory, indent=2))
