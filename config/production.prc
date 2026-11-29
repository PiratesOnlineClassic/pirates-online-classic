# Loaded after server.prc by deploy/linux/poc-server.sh on the game server.

# The website (66.179.208.91) polls UberDOG's RPC server on port 6484 for the
# server status page, so listen on every interface and allow it alongside
# 127.0.0.1. Keep port 6484 firewalled to the website (install.sh does this
# when ufw is active).
rpc-hostname 0.0.0.0
rpc-whitelist-ip 66.179.208.91
