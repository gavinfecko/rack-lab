# rack-lab

[![CI](https://github.com/gavinfecko/rack-lab/actions/workflows/ci.yml/badge.svg)](https://github.com/gavinfecko/rack-lab/actions/workflows/ci.yml)

A three-server rack that runs on a laptop, with the tooling I would want on a
real one: one inventory file as the source of truth, Ansible to configure the
servers, Prometheus and Grafana to watch them, a health check script for
hardware and OS triage, and failure drills with a runbook for each.

I built it to practice the daily work of a data center technician and a
junior DevOps engineer: bring servers into service, notice when one is
unhealthy, and fix it by following a written procedure.

```
LAB-R01 (home-lab)
+-----+------------------------+
| U12 | sw01 (switch)          |
| U11 |                        |
| U10 |                        |
| U9  | lb01 (lb)              |      lb01   nginx load balancer
| U8  |                        |      web01  nginx web server
| U7  | web01 (web)            |      web02  nginx web server
| U6  | web02 (web)            |      mon01  Prometheus + Grafana
| U5  |                        |
| U4  |                        |
| U3  | mon01 (appliance)      |
| U2  | mon01 (appliance)      |
| U1  |                        |
+-----+------------------------+
```

That drawing is the output of `tools/rackctl.py elevation`, generated from
[rack.yml](rack.yml).

![Grafana dashboard during a disk-full drill](docs/dashboard.png)

## What is in it

| Piece | What it does | Where |
|---|---|---|
| Inventory | Every device, its rack unit, serial and address. Ansible, the CLI and the tests all read this one file. | [rack.yml](rack.yml) |
| Servers | Debian with systemd and sshd, so services, timers and logs behave like a real machine. | [node/Dockerfile](node/Dockerfile), [docker-compose.yml](docker-compose.yml) |
| Provisioning | Ansible playbook: SSH hardening, login banner with rack position, node_exporter, the health check on a timer, nginx web tier and load balancer. Running it twice changes nothing. | [ansible/](ansible/) |
| Health check | Bash script that checks disk space, inodes, memory, load, failed services, network link and errors, ECC memory errors and drive SMART status. Exit code 0, 1 or 2 like a Nagios plugin, and it exports its results to Prometheus. | [tools/healthcheck.sh](tools/healthcheck.sh) |
| CLI | `rackctl`: list the rack, draw it, validate the inventory, see which servers answer, run the health check everywhere, show firing alerts. | [tools/rackctl.py](tools/rackctl.py) |
| Monitoring | Prometheus scrapes every server. Three alerts: server down, health check failing, health check stopped running. One Grafana dashboard. | [monitoring/](monitoring/) |
| Drills | One script that breaks a server four different ways. | [drills/inject.sh](drills/inject.sh) |
| Runbooks | For each failure: what you see, how to confirm, how to fix, how to prove it is fixed, and what changes on real hardware. | [runbooks/](runbooks/) |
| Tests and CI | 29 unit tests, shellcheck, ansible-lint, and an end-to-end job that boots the rack, provisions it and runs the drills. | [tests/](tests/), [.github/workflows/ci.yml](.github/workflows/ci.yml) |

## Run it

Needs Docker, Python 3 and make.

```
make up                     # build and boot the rack
make provision              # configure the servers with Ansible
source .venv/bin/activate   # puts rackctl's dependencies on the path
tools/rackctl.py check      # health check on every server
```

Then open:

- http://localhost:8080 for the site behind the load balancer (refresh to see both web servers answer)
- http://localhost:3000 for the Grafana dashboard
- http://localhost:9090/alerts for the alert rules

`make help` lists everything else. `make down` powers it off.

## A drill, start to finish

Break something:

```
$ drills/inject.sh disk-full web01
Injected disk-full on web01.
```

The health check finds it, and tells you which machine to walk to:

```
$ tools/rackctl.py check
== web01 (U7, serial LAB-SV-0002)
[OK  ] disk /       3% used
[OK  ] inodes /     1% used
[FAIL] disk /data   94% used (fail at 90%)
[OK  ] inodes /data 1% used
[OK  ] memory       83% available
[OK  ] load         0.75 on 8 CPUs
[OK  ] services     no failed units
[OK  ] nic eth0     link up, no errors
[SKIP] ecc          no EDAC memory controller (VM, or not ECC hardware)
[SKIP] smart        smartctl not installed
...
Summary: lb01=OK  web01=FAIL  web02=OK
```

About a minute later monitoring agrees:

```
$ tools/rackctl.py alerts
HealthCheckFailed  web01: the disk /data check is failing
                   runbook: runbooks/README.md
```

Then work the runbook, [runbooks/disk-full.md](runbooks/disk-full.md): find
what is using the space, remove it, and confirm the check and the alert clear.

The other drills are `service-crash`, `nic-down` and `power-off`. With
`nic-down` the server cannot be reached over SSH at all, so the fix has to be
made from the console (`make console NODE=web01`), the same way it would be
from a crash cart.

## What is real and what is simulated

Real: the servers run a full Debian userland with systemd. Ansible configures
them over SSH with a key. The load balancer really does fail over when a web
server dies. Prometheus really scrapes them and the alerts really fire.

Simulated: the servers are containers, not hardware.

- There are no physical disks, DIMMs or BMCs, so the ECC and SMART checks
  report `SKIP` in the lab. Those two checks are covered by unit tests that
  point the script at a fake `/sys` tree and a stand-in `smartctl`.
- "Power" is `docker compose kill` and `start`. The "console" is
  `docker compose exec`. Each runbook ends with what the real equivalent is
  (BMC, crash cart, link lights, optics).
- The server containers run privileged so that systemd works and a network
  link can be taken down. That is acceptable on a laptop and nowhere else.

## Details that turned out to matter

- **Round robin is per worker in nginx.** Six requests in a row all went to
  web01, because each nginx worker process keeps its own position in the
  server list. A shared `zone` in the upstream block fixed it.
- **Bringing a link back up does not bring its routes back.** After
  `ip link set eth0 up` the server could talk to its neighbours but had no
  default route. That is now a step in the NIC runbook.
- **An open port does not mean the server is alive.** With a server's link
  down, Docker's port forwarder still accepts a TCP connection for it and then
  says nothing. `rackctl ping` waits for the SSH banner instead of trusting
  the connect.
- **Noise hides real failures.** A few systemd units can never work in a
  container, and they sat in the failed list on some servers. They are masked
  in the image so that a failed unit always means something.
- **"Works on my machine" applies to awk.** The load check passed on macOS
  and on the Debian servers, then silently did nothing in CI. Ubuntu's awk is
  gawk, which reserves the word `load`, so my variable name was a fatal error
  there. CI caught it on the first run.
- **A freshly built server can look up to date when it is not.** Ansible was
  told to skip the package index refresh if it was under an hour old. A new
  image has an empty index with a brand new date, so on a fast CI runner the
  refresh was skipped and nothing could be installed. It now always refreshes.
- **A health check can report itself as broken.** The check exits 2 when it
  finds a failure. Left alone, systemd treats that as the check's own unit
  failing, and the next run lists the check as a failed service.
  `SuccessExitStatus` in the unit file prevents it.

## What I would add next

- Alertmanager, so alerts go somewhere (email or chat) instead of waiting to be looked at.
- A fourth server added only by editing `rack.yml`, with the lab and Prometheus configs generated from it.
- The same playbook and health check on a real machine with ECC memory and a BMC, to exercise the two hardware checks for real.
