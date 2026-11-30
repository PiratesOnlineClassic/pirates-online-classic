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
  moves the checkout to it, installs `requirements.txt` if it changed, and
  restarts the server. Each check also installs the checkout's updater and unit
  files if they changed and keeps the timer enabled, so changes to `deploy/linux`
  deploy too. If the checkout is missing or isn't a git checkout, it's moved
  aside (to `pirates-online-classic.broken-<time>`) and cloned again.

Everything that has to survive a fresh clone lives next to the checkout, in the
user's home:

| Path | What |
|---|---|
| `~/data` | Astron's database and the UberDOG's account, guild and friends databases. Older deploys kept these in `astron/databases`; they're copied here the first time the server starts. **Back this up.** |
| `~/bin/astrond` | Astron. Copied from `astron/astrond` if that exists, otherwise built by `install.sh`. |
| `~/resources` | The game resources. |
| `~/venv` | The servers' Python. |
| `~/personal.prc` | Private settings such as `account-server-secret`, loaded after the checkout's config. Use it instead of `config/personal.prc`, which is lost with the checkout. Set `account-server-secret` to the same value as the website's `game.account_server_secret`; never commit or share the value. |
| `~/broadcast.secret`, `~/kick.secret` | Optional, separate private administrative RPC credentials; see [configuration](configuration.md#game-administration-and-staged-signing). Keep them outside the checkout, readable only by the service and authorized operators. |

## Local update announcements

By default the updater uses the existing IP-whitelisted `cluster.systemMessage`
and sends `The game server is rebooting for an update.` verbatim. It waits ten
seconds after a successful announcement before restarting. No new secrets are
needed for the default rollout, and the website and game can update in either
order. This is **not authenticated**: any whitelisted RPC host can call the
legacy methods. Firewall the port and use a private network, VPN or TLS tunnel.

To opt into signing without breaking future update warnings:

1. Deploy the compatible game and website changes first, leaving legacy mode
   enabled. On a new installation, generate the two files once as the game
   service account (do not overwrite existing credentials without coordinating
   rotation):

   ```bash
   umask 077
   python3 -c 'import secrets; print(secrets.token_hex(32))' > ~/broadcast.secret
   python3 -c 'import secrets; print(secrets.token_hex(32))' > ~/kick.secret
   ```

2. Put their absolute paths in `~/personal.prc` as described in
   [configuration](configuration.md#game-administration-and-staged-signing);
   restart UberDOG to load them. Securely transfer the values to the website's
   private configuration, set `game.admin_rpc_mode` to `"signed"`, restart the
   website, and verify its controls. Secrets alone leave the legacy RPCs open.
3. In `/etc/default/poc-server`, set the following for `poc-update.service`
   (adjust the path for the real service account):

   ```ini
   POC_UPDATE_ANNOUNCEMENT_MODE=signed
   POC_UPDATE_BROADCAST_SECRET_FILE=/home/pirates/broadcast.secret
   ```

   `POC_USER` must be able to read the file. The updater runs its sender as
   that user and uses `POC_PYTHON` and `POC_UBERDOG_READY_ADDRESS`; the latter
   defaults to `127.0.0.1:6484` and must be whitelisted. These settings are read
   on the next service invocation. The default updater service runs as root, so
   distinct credentials alone do not isolate root from the kick file.
4. Verify the broadcast credential without sending a message, using the same
   account and Python as the updater, for example:

   ```bash
   cd /home/pirates/pirates-online-classic
   sudo -u pirates /home/pirates/venv/bin/python -m pirates.web.admin_broadcast \
     --secret-file /home/pirates/broadcast.secret --check
   ```

   Use `--rpc-url http://HOST:PORT/PRPC2` if the readiness address differs.
   The command must succeed against the upgraded, running UberDOG. Verify the
   updater's environment and a controlled update too. Only then may you set
   `rpc-admin-require-signatures #t` in `~/personal.prc` and restart UberDOG.
   Old website and updater clients cannot announce or kick in signed-only mode.

When signed mode is selected, the updater preflights the running game's policy
and verifies the broadcast credential without sending. A missing, unreadable,
short, mismatched or unsupported credential/mode fails the update **before
changing the deployed revision or restarting**, with an explicit error and no unsigned
fallback. A legacy updater configuration also fails before checkout when the
game reports signed-only mode. Fix the setting and retry the timer or service.
If the RPC is unreachable during preflight, or delivery fails after preflight,
the existing availability policy remains: log the warning and restart anyway.
Check the log before retrying an ambiguous announcement.

The standard-library sender can also be used manually after signing is
configured. A normal message receives one `[System]` prefix:

```bash
python3 -m pirates.web.admin_broadcast --secret-file /home/pirates/broadcast.secret \
  'Maintenance begins shortly.'
```

`--update-warning` instead submits the updater's fixed, unprefixed message.
These commands return nonzero on failure; an accepted response confirms
submission, not delivery to each client. The secret is read from the file,
never passed as a command-line value.

## Wardrobe protocol rollout

The wardrobe request, response and equip fields are part of
`astron/dclass/pirates.dc`. Adding DC fields changes the class hash and can
change field-number assignments, so this is a coordinated protocol upgrade,
not a server-only rollout. Stop and update Astron, the UberDOG, the AI and all
clients together; each process must load the same DC files from the same
revision. Restart Astron first, then the UberDOG and AI, and restart/reconnect
every client only after the servers are ready. The client agent does not reject
a DC hash mismatch, so a partial rollout can instead cause misleading field or
protocol errors.

The sea-chest Tattoos tab adds `requestWardrobeTattoos`,
`responseWardrobeTattoos` and `requestWardrobeTattoo`. It leaves the existing
clothing/jewelry wardrobe payloads and shop tattoo fields unchanged, but these
additional DC fields still require the synchronized rollout above. Owned tattoo
storage and the persisted tattoo DNA fields are unchanged; no database
migration or new assets are required. The tab restores the out-of-shop changes
documented in the [April 15, 2010 release notes](https://piratesonline.fandom.com/wiki/POTCO_Release_Notes_-_2010#April_15,_2010),
not a 2007 feature. Select a body slot and an owned tattoo, then **Wear**, or use
**Remove** to clear that slot without giving up ownership. The client waits for
the server's appearance update rather than changing the local pirate first.

## Potion loot rollout

Deploy the compatibility fix together with the original potion-drop change;
the original change alone sends a popup that older clients cannot display.
The fixed server uses existing per-player system messages, so released clients
do not need to be updated or restarted first. Rebuild packaged clients later
to include the tonic inventory-page refresh fix; the combat tray works on older
clients. Restart the AI to load the server changes. No Astron/DC schema,
database or resource rebuild is needed.

## Cannon ammo switching

The [June 2, 2009 release notes](https://www.disneysonlineworlds.com/POTCO_Release_Notes:_2009)
say that changing cannon ammunition no longer restarts the recharge timer.
This change is not implemented and there is no configuration option for it;
the current client continues to restart the reload on selection.

The note does not specify how switching between ammunition with different
reload times affects an in-progress reload or remaining volley. The current
cannon protocol does not report ammo selection to the server, which validates
volleys using the ammo in each shot request. A safe implementation needs
evidence of the original transition rules and coordinated client/server
state synchronization; independently setting a client flag is not sufficient.

## Installing

On a new server, or to repair one whose checkout was lost, run this as root:

```bash
curl -fsSL https://raw.githubusercontent.com/PiratesOnlineClassic/pirates-online-classic/master/deploy/linux/bootstrap.sh | bash
```

It creates the `pirates` user (set `POC_USER` to change it), clones the game
into its home if it isn't there or brings an existing checkout up to date with
the latest updater, and runs `install.sh`, which sets up the rest. It's safe to
run again.

### Servers set up before deploys ran reliably

Older updaters skipped every deploy once the checkout had local changes, local
commits or another branch checked out, and didn't install newer copies of
themselves. Repair such a server once, as root, by rerunning the bootstrap
command above (it keeps `/etc/default/poc-server`, `~/data` and
`~/personal.prc`). Then check that the timer is waiting less than a minute and
that the deploy worked:

```bash
systemctl list-timers poc-update.timer
journalctl -u poc-update -n 50
git -C ~pirates/pirates-online-classic log -1 --oneline
```

To install from an existing checkout instead, set the server up as in
[Setup](setup.md): a checkout owned by a normal user and your private settings
in `config/personal.prc`. Without `~/bin/astrond` or `astron/astrond`,
`install.sh` installs the build tools with apt and builds Astron into `~/bin`.
You don't need to install Python, the requirements or the resources yourself:
if `../resources` (next to the checkout, as in Setup) doesn't exist,
`install.sh` clones [poc-resources](https://github.com/PiratesOnlineClassic/poc-resources)
there as that user. The servers need it for data such as `WeaponGlobals.pkl`. Make sure that user can `git fetch` without a prompt
(a deploy key or a public HTTPS remote). Then, from the checkout:

```bash
sudo deploy/linux/install.sh --user pirates
```

`--user` defaults to the user running `sudo`. Without `--python`, the script
uses a virtualenv at `~USER/venv`, which the servers run from:

- it installs `python3`, `python3-venv` and `python3-pip` with apt if they're
  missing;
- it creates the venv the first time;
- it installs `requirements.txt` into the venv on every run.

New commits that change `requirements.txt` are installed into the same venv
when they're deployed. Pass `--python PATH` to use another interpreter that
already has the requirements. The script writes `/etc/default/poc-server` the first time (from
`deploy/linux/poc-server.env.example`), installs `poc-server.service`,
`poc-update.service` and `poc-update.timer`, enables them and starts the server.
Edit `/etc/default/poc-server` to change the district name, channels, branch or
PRC files, then `sudo systemctl restart poc-server`.
The server loads `config/production.prc` after `config/server.prc`, so UberDOG's
RPC server listens on every interface and accepts the website (`66.179.208.91`)
for the status page. `install.sh` opens port 6484 to that IP only when ufw is
active (set `POC_WEBSITE_IP` to change it). If your provider has its own
firewall, allow TCP 6484 from the website there too. If you bind `rpc-hostname`
to one interface instead, set `POC_UBERDOG_READY_ADDRESS` to the same address
and port. Rerun `install.sh` after
changing the unit files. It keeps an existing `/etc/default/poc-server`, except
that it sets `POC_USER` and `POC_PYTHON` to this run's user and Python.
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
deploy/linux/install.sh --user pirates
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
that was never created. Rerun `install.sh` without `--python` to create the venv,
or pass a working `--python`. The installer rewrites `POC_PYTHON`, and the next restart
picks it up.

### `WeaponGlobals.pkl file not found`

The resources aren't next to the checkout. Rerun `install.sh` to clone them, or
clone them yourself into the directory that contains the checkout.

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

A restart disconnects every player. Before restarting a running server for a deploy, the updater sends a global
system message and waits 10 seconds. RPC outages or delivery failures are logged
and the restart continues; signing configuration errors stop the deploy before
checkout as described above. Manual and recovery restarts do not send this notice.

Deploys always move the checkout to the configured branch, but never throw
local work away; each step is logged:

- changes to tracked files are stashed (`git stash list` in the checkout);
- commits that aren't on the remote branch are kept on a
  `poc-update-backup-<time>` branch, and another checked-out branch is left as
  it is;
- untracked files in the way of new files are renamed to `<file>.poc-update-<time>`;
- files in the checkout owned by another user, say after a `sudo git pull`, are
  given back to the server's user.

Keep server-only settings outside the checkout, in `~/personal.prc`.
