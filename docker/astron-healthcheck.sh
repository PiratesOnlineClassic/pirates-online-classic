#!/bin/bash
# Same readiness signal as deploy/linux/poc-server.sh: the message
# director (7199) accepting connections, plus the client agent
# (6667) - Astron only binds the client agent once every role
# (state server, database, dbss, event logger) has been created.
for port in 7199 6667; do
    (exec 3<>"/dev/tcp/127.0.0.1/$port") 2>/dev/null || exit 1
    exec 3>&- 3<&-
done
