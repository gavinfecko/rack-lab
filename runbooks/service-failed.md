# Service failed

Drill: `drills/inject.sh service-crash web01`

## What you see

- `tools/rackctl.py check` shows `[FAIL] services  failed: nginx.service`.
- `tools/rackctl.py alerts` shows `HealthCheckFailed` for the `services` check.
- The site stays up, because the load balancer skips a web server that
  refuses connections. Crash nginx on `lb01` instead and the site is down.

## Confirm

```
tools/rackctl.py ssh web01
systemctl status nginx                 # state, exit code, last few log lines
journalctl -u nginx --no-pager | tail -30
```

Read why it stopped before restarting it. The `status` output shows how the
main process ended. `code=killed, signal=KILL` means something killed it from
outside. Check whether that was the kernel running out of memory:

```
sudo journalctl -k --no-pager | grep -i -E "out of memory|oom"
```

(In the lab the servers share one kernel, so this shows memory kills from
the whole Docker VM, not just this server.)

`code=exited, status=1` usually means a bad config. For nginx, test it:
`sudo nginx -t`.

## Fix

```
sudo systemctl restart nginx
```

If it will not start, the journal says why. Fix that, do not just retry.

## Prove it

```
systemctl is-active nginx
curl -s localhost            # from the server itself
sudo rack-healthcheck
```

Then from your machine: `curl localhost:8080` a few times should show both
web servers again.

## If the alert is HealthCheckStale

The health check itself has stopped running, so "no failures reported" means
nothing. On the server:

```
systemctl list-timers rack-healthcheck.timer
systemctl status rack-healthcheck.timer rack-healthcheck.service
```

Start the timer again with `sudo systemctl enable --now rack-healthcheck.timer`,
or re-run the playbook (`make provision`), which puts it back.
