# Server down

Drill: `drills/inject.sh power-off web02`

## What you see

- `tools/rackctl.py alerts` shows `ServerDown` for the server (about a minute after it dies).
- `tools/rackctl.py ping` prints `NO ANSWER` with the server's rack unit and serial.
- The site stays up: the load balancer stops sending requests to the dead server.

## Confirm

1. Is it one server or several? One server points at that machine. Several at
   once points at something they share: the switch, a PDU, the rack network.
2. Is the machine powered on?

   ```
   docker compose ps --all web02
   ```

   `exited` means it lost power. `running` means the machine is up and the
   problem is between you and it: go to [nic-down.md](nic-down.md).

## Fix

Power it back on:

```
docker compose start web02
```

## Prove it

```
tools/rackctl.py ping
tools/rackctl.py check
curl localhost:8080      # repeat a few times: both web servers should answer
```

`ServerDown` clears on its own within a minute.

Then find out why it went down before closing the ticket. The end of the
log from before the outage is the evidence:

```
tools/rackctl.py ssh web02
journalctl --no-pager --since "-30 min" | less
```

Find the gap in the timestamps. The next boot begins at the line
`systemd-journald: Journal started`. A clean shutdown leaves "Stopping ..."
lines just before the gap. A power loss leaves nothing: ordinary entries,
then the gap, then the next boot.

(In the lab, lines tagged `kernel:` come from the Docker VM that all three
servers share, so ignore those.)

## On real hardware

- `docker compose ps` is standing in for the BMC. On a real server you would
  ask it over the management network: `ipmitool -H <bmc-ip> -U <user> chassis status`,
  then `chassis power on`. The BMC's event log (`ipmitool sel list`) is where
  power supply and thermal shutdowns are recorded.
- If the BMC does not answer either, go to the rack. Use the unit number and
  serial from `rackctl ping` to find the right machine, then check: power LEDs
  on both supplies, both power cords seated, the PDU breaker, amber fault LEDs.
- Failed part (power supply, DIMM, drive): record the server serial, the part's
  slot, and the exact error line in the ticket. The person swapping it will
  need all three.
