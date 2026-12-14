#!/bin/bash
# Refuses to start without the game resources, then replaces this
# shell with the server so it receives signals (e.g. from
# `docker compose stop`) directly.
if [ "${POC_REQUIRE_RESOURCES:-}" = "1" ] && [ ! -d /resources/phase_2 ]; then
    echo "entrypoint: game resources not found at /resources/phase_2;" \
         "clone poc-resources next to this repository (see docs/docker.md)" >&2
    exit 1
fi
exec "$@"
