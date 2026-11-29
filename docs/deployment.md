# Running a production server

`deploy/linux/` runs the server under systemd on Linux. It:

- starts Astron, then UberDOG once Astron is accepting connections, then the AI
  once UberDOG's RPC port is open, always in that order;
- starts the server at boot;
- restarts everything, in the same order, if any of the three exits, fails to
  start within five minutes, stops answering on its port three health checks
  in a row (15 seconds apart), or logs an error while still running (see
  [Errors](#errors));
- checks the remote every minute and, when a new commit has been pushed,
  fast-forwards the checkout, installs `requirements.txt` if it changed, and
  restarts the server.

## Installing

Set the server up as in [Setup](setup.md): a checkout owned by a normal user, the
Python requirements installed, `astron/astrond` built, and your private settings
in `config/personal.prc`. Make sure that user can `git fetch` without a prompt
(a deploy key or a public HTTPS remote). Then, from the checkout:

```bash
# as the pirates user, once:
python3 -m venv ~/venv && ~/venv/bin/pip install -r requirements.txt
# then:
sudo deploy/linux/install.sh --user pirates --python /home/pirates/venv/bin/python
```

`--user` defaults to the user running `sudo`, and `--python` to that user's
`python3`. The script writes `/etc/default/poc-server` the first time (from
`deploy/linux/poc-server.env.example`), installs `poc-server.service`,
`poc-update.service` and `poc-update.timer`, enables them and starts the server.
Edit `/etc/default/poc-server` to change the district name, channels, branch or
PRC files, then `sudo systemctl restart poc-server`.
If you bind UberDOG's `rpc-hostname` to another interface for the website, set
`POC_UBERDOG_READY_ADDRESS` to the same address and port. Rerun `install.sh` after
changing the unit files. It keeps an existing `/etc/default/poc-server`, except
that it sets `POC_USER` and `POC_PYTHON` to this run's `--user` and `--python`.
It refuses to install if that Python can't import the game's requirements.

The user must exist and own the checkout, and every directory above the
checkout must be readable by it. A checkout under `/root` won't work, because
other users can't enter `/root`. `install.sh` checks all of this before
installing anything. If you're logged in as root, set up a user first:

```bash
useradd --create-home --shell /bin/bash pirates
mv /root/pirates-online-classic /home/pirates/
chown -R pirates: /home/pirates/pirates-online-classic
cd /home/pirates/pirates-online-classic
runuser -u pirates -- python3 -m venv /home/pirates/venv
runuser -u pirates -- /home/pirates/venv/bin/pip install -r requirements.txt
deploy/linux/install.sh --user pirates --python /home/pirates/venv/bin/python
```

### `status=217/USER`

If `journalctl -u poc-server` shows `Failed to determine user credentials: No
such process` and `status=217/USER`, the user in the unit's `User=` line
doesn't exist. Check which one it is with
`systemctl cat poc-server | grep User=`. Then either create that user and give
it the checkout as above, or rerun `install.sh` with an existing `--user`.
systemd keeps retrying every five seconds, so the server comes up as soon as the
user exists.

### `POC_PYTHON '...' not found`

`/etc/default/poc-server` points at a Python that doesn't exist, often a venv
that was never created. Create it (see above) or rerun `install.sh` with a
working `--python`. The installer rewrites `POC_PYTHON`, and the next restart
picks it up.

## Errors

Every line Astron, UberDOG and the AI print goes to the journal, prefixed with
`[astron]`, `[uberdog]` or `[ai]`, and is checked against `POC_ERROR_PATTERN`.
By default that matches:

- Python tracebacks, from any uncaught exception or `notify.error`, including
  ones logged by a server that keeps running;
- Panda3D `Assertion failed` messages;
- Astron `FATAL` messages.

On the first match, the script records two more seconds of output so the whole
traceback is logged, then stops the AI, UberDOG and Astron and restarts them in
order. The journal shows which server logged the error. A server that exits
with an error restarts the stack immediately, whatever it printed.

To also restart on other messages, such as Astron's `ERROR` lines, set
`POC_ERROR_PATTERN` in `/etc/default/poc-server` (see the example there). Set it
empty to restart only on exits and failed health checks. An error that happens
on every start causes a restart loop; check `journalctl -u poc-server` for the
first error after each `starting` line.

## Day to day

| Task | Command |
|---|---|
| Server logs | `journalctl -fu poc-server` |
| Deploy logs | `journalctl -u poc-update` |
| Restart | `sudo systemctl restart poc-server` |
| Stop (until the next boot or deploy) | `sudo systemctl stop poc-server` |
| Deploy now | `sudo systemctl start poc-update` |
| Pause deploys | `sudo systemctl stop poc-update.timer` |

A restart disconnects every player. Deploys only fast-forward the configured
branch: if the checkout has local commits or changes to tracked files, or is on
another branch, the deploy is skipped and logged, and the running server is left
alone. Keep server-only settings in ignored files such as `config/personal.prc`.
