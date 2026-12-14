# Runbooks

One page per failure. Each follows the same order: what you see, how to
confirm it, how to fix it, how to prove it is fixed, and what would be
different on real hardware.

Start every incident the same way, from the repo root:

```
tools/rackctl.py alerts    # what does monitoring think is wrong?
tools/rackctl.py ping      # which servers answer at all?
tools/rackctl.py check     # full health check on every server that does
```

| What you see | Runbook |
|---|---|
| `ServerDown` alert, and `ping` says NO ANSWER | [server-down.md](server-down.md) |
| `ServerDown` alert, but the server is powered on | [nic-down.md](nic-down.md) |
| `[FAIL] disk ...` or `[FAIL] inodes ...` | [disk-full.md](disk-full.md) |
| `[FAIL] services ...`, or `HealthCheckStale` | [service-failed.md](service-failed.md) |
| `[FAIL] nic ...` | [nic-down.md](nic-down.md) |
| `[FAIL] ecc ...` or `[FAIL] smart ...` | Hardware fault. Not reproducible in this lab; see the notes in [server-down.md](server-down.md) on raising a parts ticket. |

To practice, break something with `drills/inject.sh` and work the runbook
without looking at what the drill did.
