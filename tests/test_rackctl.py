"""Tests for the inventory logic in rackctl, and for rack.yml itself."""

import copy
import re
import sys
from pathlib import Path

import yaml

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO / "tools"))

import rackctl  # noqa: E402

RACK = rackctl.load_rack()


def broken_rack(**changes):
    """A copy of the real rack with fields of web02 overwritten."""
    rack = copy.deepcopy(RACK)
    web02 = next(d for d in rack["devices"] if d["name"] == "web02")
    web02.update(changes)
    return rack


def test_real_inventory_is_valid():
    assert rackctl.validate(RACK) == []


def test_duplicate_ip_is_caught():
    problems = rackctl.validate(broken_rack(ip="10.42.0.11"))
    assert problems == ["ip 10.42.0.11 is used by both web01 and web02"]


def test_duplicate_serial_is_caught():
    problems = rackctl.validate(broken_rack(serial="LAB-SV-0001"))
    assert problems == ["serial LAB-SV-0001 is used by both lb01 and web02"]


def test_two_devices_in_one_unit_is_caught():
    problems = rackctl.validate(broken_rack(unit=7))
    assert problems == ["U7 is claimed by both web01 and web02"]


def test_tall_device_overlapping_its_neighbour_is_caught():
    # web02 sits in U6. At 2U tall it would also need U7, where web01 is.
    problems = rackctl.validate(broken_rack(height_u=2))
    assert problems == ["U7 is claimed by both web01 and web02"]


def test_device_above_the_top_of_the_rack_is_caught():
    problems = rackctl.validate(broken_rack(unit=13))
    assert problems == ["web02 does not fit: U13 is outside the rack"]


def test_elevation_puts_each_device_in_its_unit():
    lines = rackctl.elevation(RACK)
    assert lines[0] == "LAB-R01 (home-lab)"
    # Line 1 is the top border, so U12 is on line 2 and U1 on line 13.
    assert "U12" in lines[2] and "sw01" in lines[2]
    assert "U7" in lines[7] and "web01" in lines[7]
    # mon01 is 2U tall, so it shows in both U3 and U2.
    assert "mon01" in lines[11] and "mon01" in lines[12]
    assert lines[13].split("|")[2].strip() == ""


def test_lab_servers_are_reached_through_their_forwarded_port():
    web01 = next(d for d in RACK["devices"] if d["name"] == "web01")
    assert rackctl.ssh_address(web01) == ("127.0.0.1", 2211)


def test_real_servers_are_reached_on_their_own_ip():
    assert rackctl.ssh_address({"name": "db01", "ip": "10.0.0.5"}) == ("10.0.0.5", 22)


# rack.yml is the source of truth, but the lab and Prometheus keep their own
# lists. These tests fail if someone adds a server to one and forgets the others.

def test_every_server_exists_in_the_lab_with_the_same_address():
    compose = yaml.safe_load((REPO / "docker-compose.yml").read_text())
    for server in rackctl.servers(RACK):
        service = compose["services"][server["name"]]
        assert service["networks"]["rack"]["ipv4_address"] == server["ip"]
        assert f"127.0.0.1:{server['ssh_port']}:22" in service["ports"]


def test_every_server_is_scraped_by_prometheus():
    prometheus = yaml.safe_load((REPO / "monitoring" / "prometheus.yml").read_text())
    targets = prometheus["scrape_configs"][0]["static_configs"][0]["targets"]
    assert sorted(targets) == sorted(f"{s['name']}:9100" for s in rackctl.servers(RACK))


def test_every_alert_points_at_a_runbook_that_exists():
    alerts = yaml.safe_load((REPO / "monitoring" / "alerts.yml").read_text())
    for rule in alerts["groups"][0]["rules"]:
        runbook = rule["annotations"]["runbook"]
        assert re.fullmatch(r"runbooks/[\w-]+\.md", runbook)
        assert (REPO / runbook).exists(), f"{rule['alert']} points at missing {runbook}"
