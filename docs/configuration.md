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
