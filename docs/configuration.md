# Configuration

The game and the servers are configured with Panda3D `.prc` files in `config/`.
Each line is `setting value`, `#t`/`#f` are true/false, and a `#` starts a
comment.

## Which files load

| Process | Loads, in order |
|---|---|
| Client (`pirates.piratesbase.PiratesStart`) | `general.prc`, `dev.prc`, `performance.prc`, then `personal.prc` |
| UberDOG and AI (`ServiceStart`) | `general.prc`, `dev.prc`, `server.prc`, then `personal.prc`, then the command-line options |

A setting that appears in a later file wins. **Put your own changes in
`config/personal.prc`.** It's git-ignored, loads last, and is read by the client
and both servers, so it overrides everything without leaving you with a dirty
checkout. Create it if it doesn't exist.

Restart the process after changing a setting. The client and servers only read
these files at startup.

## The tutorial

| Setting | Default | Effect |
|---|---|---|
| `skip-tutorial` | `#f` | New pirates skip the tutorial and start in Port Royal. |
| `force-tutorial-complete` | `#f` | Treat every pirate as having finished the tutorial. |
| `force-tutorial` | `#t` in `general.prc`, `#f` in `dev.prc` | Always run the tutorial for new pirates. |

To skip the tutorial while developing, put this in `personal.prc`:

```
skip-tutorial #t
force-tutorial-complete #t
```

## Accounts and access

| Setting | Where | Effect |
|---|---|---|
| `accountdb-type` | `server.prc` | `developer` (default): log in with any username, no password, and the account is created on first login. `remote` checks tokens against an account server. |
| `want-dev-access` | `dev.prc` | `#f` (default) gives new accounts player access (100), with no [magic words](magic-words.md). `#t` gives new developer accounts access level 600. |
| `min-access-level` | | Raises every account to at least this access level. |
| `want-membership` | `general.prc` | `#f` (default) gives everyone Unlimited Access. `#t` turns on the Freebooter (Basic Access) limits. |
| `default-account-access` | | With membership on, the access new accounts get (for example `FULL`). |

For website authentication, set these in the server's private configuration:

```
accountdb-type remote
account-server-endpoint https://<website>/api/csm/
account-server-secret <same value as the website's game.account_server_secret>
```

The client sends its username as the existing login identifier and the separate
`POC_TOKEN` in the existing authentication field. UberDOG posts both to
`auth/verify`, signing the timestamp and JSON body with the shared secret.
The website checks that it issued the token, that it is unexpired and belongs to
that username, and that the account is still allowed to play. Tokens last 30
minutes and may be reused within that window; password/account changes revoke
them through the website's account token handling. No website outage falls back
to developer authentication. HTTP is allowed only for loopback development;
production requires HTTPS and a trusted certificate. `account-server-timeout`
defaults to five seconds.

## World and NPCs

| Setting | Default | Effect |
|---|---|---|
| `shard-type` | `1` | AI district type: `1` main, `2` low-latency, `3` welcome. Pass `--shard-type 3` to that AI's start script for a welcome shard. |
| `want-welcome-worlds` | `#f` | Client: start eligible pirates in the welcome world. Enable this when a welcome shard is running. |
| `want-townfolk` / `want-enemies` / `want-animals` | `#t` | Spawn that kind of NPC. Turn them off for a faster AI start while you work on something else. |
| `want-random-bosses` | `#f` in `dev.prc` | Let ordinary spawns occasionally roll a boss. |
| `want-island-barriers` | `#t` | The invisible walls around islands. |
| `want-npc-fleets` / `npc-fleet-pop-max` / `npc-fleet-spawn-delay` | `#t` / `2` / `300` | NPC fleets sailing in formation: whether they spawn, how many are kept at sea, and roughly how many seconds pass between checks to replace sunk fleets. |
| `disable-blockers` | `#t` in `dev.prc` | Turn off the quest blockers that fence off areas until you reach that point in the story. |
| `teleport-all` | `#f` | Client: teleport to any island from the map, even before Tia Dalma's compass. |
| `want-rpc-server` / `rpc-port` | `#t` / `6484` | The UberDOG's local RPC endpoint. |

## Graphics and performance (client)

| Setting | Default | Effect |
|---|---|---|
| `win-size` | `800 600` | Window size. |
| `fullscreen` | `#f` | Fullscreen. |
| `want-seapatch` | `#t` | Animated ocean. Its waves are recomputed in Python every frame (about 2.5x cheaper since the sea's vertex update works on the raw vertex array), and it is still one of the biggest per-frame costs in Port Royal and at sea, so turn it off if you're short on FPS. |
| `want-low-end-water` | `#f` | A cheaper ocean. |
| `want-shaders` / `want-grass` / `want-particles` | `#t` | Shader effects, grass and particle effects. |
| `want-enhanced-shaders` | `#f` | Optional directional lighting, scene edge smoothing, warm highlights, cool shadows and soft glow. The post-processing requires GLSL and shaders enabled and is skipped when HDR is active; the time-of-day lighting adjustment still applies. Adds a full-resolution scene buffer and a quarter-resolution glow buffer; the interface is unaffected. |
| `want-avatar-shadows` | `#t` | Shadows under pirates. |
| `clock-frame-rate` | `120` | Frame rate cap. |
| `load-display` | `pandagl` | Graphics backend. |

Many of these can also be changed in-game under **Options**, which saves them to
`game_options.txt`.

## A known Panda3D crash

On some machines the client, and occasionally the AI, crashes with assertion
spam from `simpleHashMap.I` / `renderAttrib.cxx`, ending in
`RenderState.garbageCollect`. Until the root cause is fixed, this
`personal.prc` workaround stops it:

```
uniquify-states #f
uniquify-transforms #f
state-cache #f
garbage-collect-states #f
```

It costs a little memory and some performance. Remove it once the fix lands.

## Environment variables (client)

| Variable | Meaning |
|---|---|
| `POC_USERNAME` | Your account username, used as the game login identifier. |
| `POC_TOKEN` | The separate website-issued authentication token; required on remote servers. |
| `POC_GAMESERVER` | Address of the client agent, `127.0.0.1` for a local server. Port 6667 is the default. |
| `GAME_ENVIRONMENT` | `DEV` on local and development servers; adds the in-game feedback (?) button. |
| `GAME_SHOW_ADDS` | `NO` hides the membership upsell popups. |

## Website server status

UberDOG's XML-RPC endpoint is `/PRPC2` on `rpc-hostname` (default `127.0.0.1`)
and `rpc-port` (default `6484`). Set the website's `game.rpc_url` to that endpoint.
For separate hosts, bind `rpc-hostname` to an interface reachable through your
private network or tunnel and add the website's source IP to `rpc-whitelist-ip`.
The Linux deploy does this with `config/production.prc`. Restrict the port with a firewall; do not expose administrative RPC publicly.
Use a VPN/private network or TLS tunnel for RPC, and protect the client-agent
connection too: the game login carries a bearer token.

### Game administration and staged signing

The website's `/staff/admin`, existing `/staff` controls and updater use the
same UberDOG RPC endpoint. With no new settings, the existing
`cluster.systemMessage`, `cluster.systemMessageChannel` and
`cluster.kickChannel`, plus `newsManager.startHoliday` and
`newsManager.stopHoliday`, calls remain available to IP-whitelisted hosts. This
allows website and game updates in either order. **The whitelist is not
authentication:** any whitelisted host can issue these actions. Use the
firewall and a private network, VPN or TLS tunnel; do not expose RPC publicly.

Signed administration is an opt-in. Generate **two different** cryptographically
random secrets of at least 32 UTF-8 bytes (for example,
`python3 -c 'import secrets; print(secrets.token_hex(32))'`). Do not reuse the
account-server secret. Store them in separate private UTF-8 files outside the
checkout, readable by the game service account. Only authorized announcement
senders should additionally read the broadcast file. For example, add to
`~/personal.prc`:

```
rpc-broadcast-secret-file /home/pirates/broadcast.secret
rpc-kick-secret-file /home/pirates/kick.secret
```

In the website's private `config/local.json`, set `game.admin_rpc_mode` to
`"signed"` and set `game.broadcast_secret` and `game.kick_secret` to the
corresponding file contents. Restart UberDOG after changing its secrets and
restart the website after changing its configuration. The signed client never
falls back to legacy on failures or misconfiguration. For non-file game
configurations, `rpc-broadcast-secret` and `rpc-kick-secret` can instead hold
the values in a private PRC; a configured `-file` path takes precedence and an
unreadable file fails closed. Empty or short secrets disable the corresponding
signed action. Reusing the broadcast secret as the kick secret disables kicks.

Signed holiday controls additionally require a third, distinct secret of at
least 32 UTF-8 bytes. Put it in a protected file and set
`rpc-holiday-secret-file` in the private PRC, and set `game.holiday_secret`
to the same value in the website's private configuration. Restart UberDOG and
the website. `rpc-holiday-secret` is supported when a file is not configured;
an unreadable configured file fails closed. Missing, short or reused holiday
credentials disable signed holiday actions, not broadcasts or kicks.

**Setting secrets does not disable unsigned RPC.** After upgrading both
services, configuring and verifying the signed website *and the signed updater*
as described in [deployment](deployment.md#local-update-announcements), opt
into rejecting the five legacy mutation methods above by adding:

```
rpc-admin-require-signatures #t
```

Restart UberDOG for this setting to take effect. An invalid value also disables
unsigned calls. Signed actions with missing, invalid or mismatched credentials
fail explicitly; there is no unsigned fallback. The old channel-targeted
`cluster.systemMessageChannel` has no signed replacement: migrate any other
clients that use it before enabling signed-only mode. Other legacy RPC services
still rely on the IP whitelist, even in signed-only mode. The updated game also
rejects unsigned holiday start/stop calls in signed-only mode; migrate any other
clients and configure the holiday secret before relying on holiday controls.

The signed protocol is `admin.getChallenge()` followed by
`admin.broadcastSystemMessage(message, issued_at, challenge, signature)` or
`admin.kickChannel(channel, reason, message, issued_at, challenge, signature)`,
`admin.startHoliday(holiday_id, duration_seconds, issued_at, challenge, signature)`
or `admin.stopHoliday(holiday_id, issued_at, challenge, signature)`.
The challenge is a random, server-issued, one-use token valid for 30 seconds;
restarting UberDOG invalidates outstanding tokens. The signature is a lowercase
HMAC-SHA256 hex digest of the UTF-8 JSON array
`["poc-admin-v1", method, issued_at, challenge, arguments]`, using the relevant
secret, `ensure_ascii=False` and separators `(',', ':')`. The updater also uses
signed `checkBroadcastAuthorization` (no side effect) and `announceUpdate`
(fixed verbatim update text), each with an empty arguments array. The
IP-whitelisted `admin.getPolicy` reports whether signatures are required; it
does not expose credentials. RPC results remain JSON strings with the existing
result codes.

Normal signed announcements use the existing global client-agent system-message
datagram with a single `[System]` prefix. The website adds the same prefix when
using legacy RPC; direct legacy calls remain verbatim. UberDOG logs submitted
actions, and the website records the acting administrator and outcome. A
successful response means the datagram was submitted, not that every client
received it. A timeout is ambiguous and must not be blindly retried.

The staff holiday controls use the game server's supported holiday IDs and
start an event on currently connected districts for 1 to 31,536,000 seconds.
They do not extend an event already running. A manually stopped active
scheduled event is suppressed until its current scheduled window ends. Manual
changes do not survive district restarts or automatically apply to districts
that join later. A successful RPC response confirms submission, not execution
by every district; check the district reports before retrying.

### Status and live statistics

Each AI sends a district heartbeat every 15 seconds. UberDOG drops district
snapshots after 60 seconds without an update. The website polls every 30 seconds
and reports online only when UberDOG responds and at least one live district is
present. An expired website cache is unavailable, not an online result.

Each heartbeat also carries anonymous district statistics
(`pirates/distributed/DistrictStatsAI.py`): pirates per island or area (`At Sea`
covers ships and open water), pirates in combat, live enemies and those
fighting, deployed player ships docked and at sea, and NPC ships and flagships.
`gameStats.getStats` (`pirates/uberdog/GameStatsUD.py`) adds them up across the
live districts with UberDOG's own numbers: uptime, `server-version` and git
revision, peak population since start, active holiday events, guild and account
totals (re-read every `game-stats-refresh-interval` seconds, default 60), and
accounts and pirates created today (UTC) and since start. Those creation counts
live in memory and restart from zero with UberDOG. No avatar, account or
address ever leaves the server through it.

The launch scripts in `darwin/` and `win32/` set these for you.
