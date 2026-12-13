#!/bin/bash
# Runs a Python server (UberDOG or AI) and keeps its connection to
# Astron honest. The OTP servers do not reconnect to the message
# director by themselves: if Astron restarts, a server that only
# notices a dead socket idles forever. So when this process's
# established connection to Astron's message director has been gone
# for ~30s, exit and let Docker's restart policy bring the server
# back against the new Astron (deploy/linux/poc-server.sh restarts
# the whole stack for the same reason). Forwards SIGTERM/SIGINT to
# the server so `docker compose down` shuts it down cleanly.
set -u

if [ "${POC_REQUIRE_RESOURCES:-}" = "1" ] && [ ! -d /resources/phase_2 ]; then
    echo "entrypoint: game resources not found at /resources/phase_2;" \
         "clone poc-resources next to this repository (see docs/docker.md)" >&2
    exit 1
fi

astron_host="${POC_ASTRON_HOST:-astron}"
astron_port="${POC_ASTRON_PORT:-7199}"
missing_limit="${POC_MD_MISSING_LIMIT:-15}"  # checks, 2s apart

"$@" &
pid=$!
trap 'kill -TERM "$pid" 2>/dev/null' TERM INT

port_hex=$(printf '%04X' "$astron_port")

# Succeeds while $pid holds an ESTABLISHED socket to Astron.
md_connected() {
    local ip_hex="$1" sl local remote state rest
    while read -r sl local remote state rest; do
        if [ "$state" = "01" ] && [ "$remote" = "$ip_hex:$port_hex" ]; then
            return 0
        fi
    done < "/proc/$pid/net/tcp" 2>/dev/null
    return 1
}

seen=0
missing=0
while kill -0 "$pid" 2>/dev/null; do
    ip=$(getent hosts "$astron_host" 2>/dev/null | awk 'NR == 1 { print $1 }')
    if [ -n "$ip" ]; then
        o1=${ip%%.*}; rest1=${ip#*.}
        o2=${rest1%%.*}; rest2=${rest1#*.}
        o3=${rest2%%.*}; o4=${rest2#*.}
        ip_hex=$(printf '%02X%02X%02X%02X' "$o4" "$o3" "$o2" "$o1")
        if md_connected "$ip_hex"; then
            seen=1
            missing=0
        elif [ "$seen" = 1 ]; then
            missing=$((missing + 1))
            if [ "$missing" -ge "$missing_limit" ]; then
                echo "entrypoint: connection to Astron lost; exiting so Docker restarts this server" >&2
                kill -TERM "$pid" 2>/dev/null
                break
            fi
        fi
    fi
    sleep 2
done

wait "$pid" 2>/dev/null
exit $?
