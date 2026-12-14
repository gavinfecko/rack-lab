# Disk full

Drill: `drills/inject.sh disk-full web01`

## What you see

- `tools/rackctl.py check` shows `[FAIL] disk /data  94% used (fail at 90%)`.
- `tools/rackctl.py alerts` shows `HealthCheckFailed` for the `disk /data` check.
- Nothing is broken yet. That is the point of alerting at 90%: a completely
  full disk is when services start failing in confusing ways.

## Confirm

```
tools/rackctl.py ssh web01
df -h /data                     # how full, and is it really this filesystem?
sudo du -xh /data | sort -h | tail   # what is taking the space?
ls -lh /data
```

`du -x` stays on one filesystem, so it does not wander into other mounts.

If `df` shows free space but writes still fail with "No space left on device",
check inodes: `df -i /data`. Millions of tiny files can use up every inode
while most of the disk is still empty. The health check reports this as
`[FAIL] inodes ...`.

## Fix

Work out what the big file is before deleting anything. In the drill it is a
runaway log:

```
sudo rm /data/debug.log
```

If a running process still has the file open, `rm` does not give the space
back until that process closes it. `sudo lsof +L1` lists deleted files that
are still held open. The fix is then to restart that service, or to empty the
file in place instead of deleting it: `sudo truncate -s 0 /data/debug.log`.

## Prove it

```
df -h /data
sudo rack-healthcheck
```

The alert clears within about two minutes (one health check run, then one
Prometheus evaluation).

## On real hardware

- Same commands. The usual culprits are logs with no rotation, core dumps,
  and old package caches (`/var/log`, `/var/crash`, `/var/cache/apt`).
- Deleting a file fixes today. The ticket is not done until whatever wrote
  the file is fixed too: add log rotation, or cap the size.
