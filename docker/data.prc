# Persists the UberDOG's semidbm stores on the /data volume instead
# of the defaults under astron/databases/. Same settings, and the
# same layout, as deploy/linux/poc-server.sh uses natively. Loaded
# after config/server.prc (see the command in docker-compose.yml).
account-bridge-filename /data/account-bridge
accessories-bridge-filename /data/accessories-bridge
code-redemption-bridge-filename /data/code-redemption-bridge
guild-db-filename /data/guilds
player-friends-filename /data/player-friends
