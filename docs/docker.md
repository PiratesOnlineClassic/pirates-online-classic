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

Services start in dependency order — Astron, then the UberDOG,
then the AI — and each restarts automatically if it crashes.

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

The UberDOG must be running before the AI registers its district
(otherwise the district never shows up in the shard list), which
is why the AI depends on it in `docker-compose.yml`. On a loaded
machine the AI can still occasionally beat the UberDOG to
readiness; if the district list is empty, restart the AI
(`docker compose restart ai`) once the UberDOG log shows
`UberDOG ready!`.

## Ports

Only one port reaches the host, bound to localhost:

| Port | What | Where |
|---|---|---|
| 6667 | Client agent — the game client connects here | `127.0.0.1` on the host, Astron in the container |
| 7199, 7197 | Message director, event logger | Compose network only |
| 6484 | UberDOG RPC (`/PRPC2`) | Compose network only |

Everything else stays inside the Compose network. In particular
the RPC port is **not** published by default; to call it from a
website on the host, add a local Compose override (see
[Configuration](#configuration)) publishing
`127.0.0.1:6484:6484` on the `uberdog` service — and keep it on
localhost, as the signed-RPC notes in
[configuration](configuration.md#website-server-status) explain.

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
fresh, run `docker compose down -v` (this deletes the volume —
back up pirates you care about first, e.g. with
`docker compose exec astron tar -cf - /data | tar -xf -` on a
host with tar, or `docker run --rm -v pirates-online-classic_poc-data:/data -v "$PWD":/backup busybox tar -cf /backup/poc-data.tar /data`).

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
: They cannot see `phase_2` under `/resources`. Clone
`poc-resources` next to this repository, or set
`POC_RESOURCES_PATH` in `.env` to where it is.

**The district list is empty in the client**
: The AI must start after the UberDOG. Check the logs — the
UberDOG should show `UberDOG ready!` and the AI
`District (…) is now ready.` — and restart the AI
(`docker compose restart ai`) if it registered too early.

**Port 6667 is already in use on the host**
: A native `astrond` is probably running. Stop it, or set
`POC_CLIENT_PORT` in `.env` to a free port and point the client's
`POC_GAMESERVER` at `127.0.0.1:<port>`.

**Code changes do not show up**
: The server image contains a snapshot of this repository, so
rebuild after editing code: `docker compose up -d --build`.

**Astron restarted but the UberDOG/AI lost their connection**
: Astron is the root of the stack; if it dies, its clients do not
currently reconnect by themselves (the native supervisor in
[deployment](deployment.md) restarts the whole stack for this
reason). Bring the stack back with `docker compose restart`
(no service name) or `docker compose up -d`.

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
