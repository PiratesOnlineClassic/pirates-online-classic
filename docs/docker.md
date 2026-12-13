# Docker development backend

Docker Compose runs the three server processes — Astron, the
UberDOG and one AI district — in containers, while the game client
stays native on the host and connects to `127.0.0.1:6667`. Nothing
about the native install changes: [setup](setup.md) and
[deployment](deployment.md) work exactly as before, and the Docker
setup reuses the same configuration files, data layout and
credentials as the Linux deployment.

## What you need

- Docker with the Compose plugin (Docker Desktop on Windows/macOS,
  or `docker` + `docker-compose-plugin` on Linux).
- The game resources next to this repository, as in
  [setup](setup.md#1-get-the-code-and-the-resources):
  `../resources` with `phase_2` … `phase_5`. They are bind-mounted
  read-only into the UberDOG and AI containers; nothing is copied
  into the images. If yours lives elsewhere, set
  `POC_RESOURCES_PATH` (see [Configuration](#configuration)).

Building the images needs network access (to fetch the pinned
Astron source and the Python packages) and takes a few minutes the
first time; Astron compiles from source.

## Quick start

From the repository root:

```bash
docker compose up -d --build
```

Services start in dependency order, gated on readiness exactly as
the native supervisor in [deployment](deployment.md) gates them:
the UberDOG starts once Astron is accepting connections, and the
AI starts only once the UberDOG's RPC server answers a ping —
which happens after its global services are initialized, so the
AI's district registers properly. Each service also restarts
automatically if it crashes.

Follow the logs with `docker compose logs -f`. The AI is ready
once it logs `District (Abassa) is now ready.`

Then start the native client as usual — on Windows,
`win32\start_dev.bat`, choosing **#1 - Localhost** — and log in
with any username. The client connects to `127.0.0.1:6667`, which
Compose publishes to Astron's client agent.

Stop the backend with:

```bash
docker compose down
```

Accounts, pirates and logs survive `down` (see
[Where the data lives](#where-the-data-lives)).

## How it fits together

| Service | Image | Runs | Publishes |
|---|---|---|---|
| `astron` | built from [`docker/Dockerfile.astron`](../docker/Dockerfile.astron) | `astrond` (PiratesOnlineClassic/Astron at a pinned revision, allow-listed `-Wno-error=maybe-uninitialized` for modern GCC) | `127.0.0.1:6667` only |
| `uberdog` | [`docker/Dockerfile.server`](../docker/Dockerfile.server) (shared) | `python -m pirates.uberdog.ServiceStart` | — |
| `ai` | same image as the UberDOG | `python -m pirates.ai.ServiceStart --district-name …` | — |

One Python image serves both the UberDOG and the AI: they are the
same codebase, differing only in the command Compose passes. Both
run as the unprivileged `poc` user (no root, no privileged
containers, `no-new-privileges`).

Startup ordering follows `deploy/linux/poc-server.sh`: Astron's
healthcheck requires the message director and client agent ports
(the client agent only binds once every Astron role exists); the
UberDOG's requires `cluster.ping` to answer on its RPC port,
which only happens after its global services are up — so the AI,
which depends on that healthcheck, cannot register its district
before the UberDOG is ready to see it.

If Astron itself restarts, the Python servers do not reconnect by
themselves (the native supervisor restarts the whole stack for
this reason). Their container entrypoint therefore watches the
process's connection to Astron's message director: if it has been
gone for about 30 seconds, the entrypoint exits and Docker's
restart policy brings the server back against the new Astron.
This was verified end-to-end: killing `astrond` brought all three
services back with Abassa re-registered, with no manual step. If
you ever need to force it, wait for Astron to be healthy
(`docker compose ps`) and run `docker compose restart uberdog ai`.

## Ports

Only one port reaches the host, bound to localhost:

| Port | What | Where |
|---|---|---|
| 6667 | Client agent — the game client connects here | `127.0.0.1` on the host, Astron in the container |
| 7199, 7197 | Message director, event logger | Compose network only |
| 6484 | UberDOG RPC (`/PRPC2`) | Compose network only |

Everything else stays inside the Compose network. In particular
the RPC port is **not** published: it accepts commands from
whitelisted hosts (see
[configuration](configuration.md#website-server-status)), so it
stays on the Compose network only, reachable by the servers
themselves. A website that needs it should run on that network
too, or behind the private-network setup described there.

## Where the data lives

One named volume, `poc-data`, is mounted at `/data` in the Astron
and UberDOG containers, with the same layout
[deployment](deployment.md) uses natively:

| Path in `/data` | What |
|---|---|
| `astrondb/` | Astron's YAML database: accounts, pirates, inventories, ships |
| `account-bridge`, `accessories-bridge`, `code-redemption-bridge`, `guilds`, `player-friends` | UberDOG `semidbm` stores |
| `logs/events-*.log` | Event log: logins, magic words, suspicious activity |

`docker compose down` keeps the volume; recreating containers or
rebuilding images does not touch it. To wipe the server and start
fresh, run `docker compose down -v` (this deletes the volume).

To back up, stop the database writers first so the tarball is a
consistent snapshot, then archive the volume from a throwaway
container (adjust the volume name to your project, e.g. with
`docker volume ls`):

```bash
docker compose stop
docker run --rm -v pirates-online-classic_poc-data:/data:ro \
  -v "$PWD:/backup" debian:bookworm-slim \
  tar -czf /backup/poc-data-backup.tar.gz -C /data .
docker compose up -d
```

This procedure was verified: restoring the tarball into a scratch
volume reproduced all 21 database/log files byte-for-byte
(SHA-256). To restore for real, stop the stack, empty `/data`
through a throwaway container (`rm -rf /data/*` in one), extract
the tarball the same way, and `docker compose up -d`. Keep
backups out of version control (`poc-data-backup.tar.gz` is
git-ignored).

Logs on stdout are capped (10 MB × 3 per service); the full event
log is in `/data/logs` above.

## Configuration

Defaults live in `docker-compose.yml`. To override them without
editing it, copy [`.env.example`](../.env.example) to `.env`
(git-ignored) and set:

| Variable | Default | Effect |
|---|---|---|
| `POC_RESOURCES_PATH` | `../resources` | Where the resources checkout is |
| `POC_CLIENT_PORT` | `6667` | Host port for `127.0.0.1:<port>` |
| `POC_DISTRICT_NAME` | `Abassa` | The AI's district name |

Gameplay configuration still comes from `config/*.prc` inside the
image, exactly as natively — except that `config/personal.prc` is
machine-local and is deliberately **not** baked into the image
(it is in `.dockerignore`). To use one in the containers, mount
it and point `POC_PERSONAL_CONFIG` at it with a Compose override,
e.g. `docker-compose.override.yml` (also git-ignored):

```yaml
services:
  uberdog:
    volumes:
      - ./config/personal.prc:/run/personal.prc:ro
    environment:
      POC_PERSONAL_CONFIG: /run/personal.prc
  ai:
    volumes:
      - ./config/personal.prc:/run/personal.prc:ro
    environment:
      POC_PERSONAL_CONFIG: /run/personal.prc
```

The pinned Astron revision is the `ASTRON_REVISION` build arg in
`docker/Dockerfile.astron`; bump it deliberately and rebuild, the
same care as updating a native `astrond` binary.

## Everyday commands

```bash
docker compose up -d --build   # build (first time / after code changes) and start
docker compose ps              # status
docker compose logs -f         # all services; add a service name for one
docker compose restart ai      # restart one service
docker compose down            # stop everything (data kept)
docker compose down -v         # stop and delete all data
```

## Troubleshooting

**The UberDOG or AI exits saying it cannot find the resources**
: They cannot see `phase_2` under `/resources`, and their
entrypoint refuses to start. The bind mount uses
`create_host_path: false` so Compose will not silently invent an
empty resources directory (Docker Desktop on Windows may still
create the empty host folder; the entrypoint check is what
guarantees a loud failure either way). Clone `poc-resources`
next to this repository, or set `POC_RESOURCES_PATH` in `.env`
to where it is.

**The district list is empty in the client**
: The AI starts only after the UberDOG answers its RPC ping, so
this should not happen from a cold start. Check the logs anyway
— the UberDOG should show `UberDOG ready!` and the AI
`District (…) is now ready.` — and restart the AI
(`docker compose restart ai`) if needed.

**Port 6667 is already in use on the host**
: A native `astrond` is probably running. Stop it, or set
`POC_CLIENT_PORT` in `.env` to a free port and point the client's
`POC_GAMESERVER` at `127.0.0.1:<port>`.

**Code changes do not show up**
: The server image contains a snapshot of this repository, so
rebuild after editing code: `docker compose up -d --build`.

**Astron restarted but the UberDOG/AI look stuck**
: Give it a minute: the entrypoint watchdog described above
exits each Python server once its message-director connection
has been gone ~30s, and Docker restarts it against the new
Astron. To force it sooner, wait for Astron to be healthy
(`docker compose ps`) and run
`docker compose restart uberdog ai`.

## Limitations

- Development only: a single AI district, the developer account
  database from `config/server.prc`, and the client agent bound
  to localhost. Production hosting stays with
  [deployment](deployment.md).
- The client runs natively; there is no containerised client.
- Verified on Windows 11 with Docker Desktop (WSL 2). The setup
  uses no platform-specific paths, but Linux/macOS Docker Desktop
  behaviour (especially bind-mounts of `../resources`) has not
  been exercised by the maintainers.
