"""UberDOG readiness check: its RPC server answers a ping.

poc-server.sh (deploy/linux) waits for port 6484 because the RPC
server only starts after the UberDOG's global services are up.
Pinging cluster.ping proves the same thing one step further: the
RPC handlers are registered and responding, i.e. the UberDOG has
finished initializing and an AI registering its district now will
be seen.
"""
import json
import socket
import sys
import xmlrpc.client

socket.setdefaulttimeout(3)

try:
    proxy = xmlrpc.client.ServerProxy('http://127.0.0.1:6484/PRPC2')
    result = json.loads(proxy.cluster.ping('healthcheck'))
except Exception:
    sys.exit(1)

sys.exit(0 if result.get('code') == 200 else 1)
