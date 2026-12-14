# Network link down

Drill: `drills/inject.sh nic-down web01`

## What you see

- `tools/rackctl.py alerts` shows `ServerDown`, the same as a dead server.
- `tools/rackctl.py ping` prints `NO ANSWER`.
- But the machine is powered on: `docker compose ps web01` says `running`.

A server that is up but unreachable is a network problem until proven otherwise.

## Confirm

SSH cannot work, so use the console. In the lab that is:

```
make console NODE=web01
```

Then, on the server:

```
rack-healthcheck         # [FAIL] nic eth0  link is down
ip -brief link           # is the interface UP or DOWN?
ip -brief addr           # does it still have its address?
ip route                 # is there a default route?
```

Work up from the bottom: link first, then address, then route. There is no
point checking routes on an interface with no link.

## Fix

```
ip link set eth0 up
ip route                 # the default route was removed when the link dropped
ip route add default via 10.42.0.1
```

The second half is easy to miss. Bringing the link back does not bring back
routes that were removed with it, so the server answers its neighbours on the
rack network but cannot reach anything beyond it.

## Prove it

On the server: `rack-healthcheck` and `ping -c 2 10.42.0.1`.
From your machine: `tools/rackctl.py ping`, then `tools/rackctl.py alerts`
a minute later.

## On real hardware

- The console is the BMC's remote console (`ipmitool sol activate`) or a
  crash cart at the rack.
- `ip -brief link` showing `NO-CARRIER` means the port is enabled but sees no
  signal. That is physical: check the link lights at both ends, reseat the
  cable, then swap the cable, then the optic, then try another switch port.
  Change one thing at a time so you know which one fixed it.
- `[WARN] nic ... rx/tx errors` with the link up is the early version of the
  same problem: a dirty fiber, a failing optic or a damaged cable.
  `ethtool -S eth0` shows which error counters are climbing.
- If the link is good at the server, the port may be shut down or in the
  wrong VLAN on the switch. That is the network team's side: give them the
  switch port from the cable label.
