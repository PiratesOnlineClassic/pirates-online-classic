"""
Live, aggregate game statistics for the website's server status page.

The districts send their numbers with each status heartbeat (see
DistrictTrackerAI and DistrictStatsAI), the DistrictTrackerUD keeps the latest
of each, and this adds the cluster-wide numbers only the UberDOG knows. The
gameStats.getStats RPC method returns all of it.

The RPC server runs on its own thread, so anything that touches the UberDOG's
databases is read on the main thread every so often and cached here; the RPC
call itself only copies numbers under a lock. Nothing here identifies a player.
"""

import datetime
import os
import re
import subprocess
import threading
import time

from direct.directnotify.DirectNotifyGlobal import directNotify
from direct.task.TaskManagerGlobal import taskMgr
from panda3d.core import ConfigVariableDouble, ConfigVariableString

from pirates.web.RPCGlobals import rpcservice
from pirates.web.RPCServiceUD import RPCServiceUD

SHARD_TYPE_NAMES = {1: 'main', 2: 'lowLatency', 3: 'welcome'}

DISTRICT_COUNTERS = ('playerShips', 'playerShipsDocked', 'playerShipsAtSea', 'npcShips', 'flagships',
                     'enemies', 'enemiesInCombat', 'playersInCombat')


def utcDay(now=None):
    return datetime.datetime.fromtimestamp(now if now is not None else time.time(),
                                           datetime.timezone.utc).strftime('%Y-%m-%d')


def getHolidayTitle(holidayId):
    try:
        from pirates.ai import HolidayGlobals
        name = HolidayGlobals.getHolidayName(holidayId)
    except Exception:
        name = None

    if not name:
        return 'Event %s' % holidayId

    return re.sub(r'(?<=[a-z])(?=[A-Z])|(?<=[A-Z])(?=[A-Z][a-z])', ' ', name)


def getRevision():
    root = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    try:
        return subprocess.run(['git', '-C', root, 'rev-parse', '--short', 'HEAD'], capture_output=True,
                              text=True, timeout=2).stdout.strip() or None
    except Exception:
        return None


def toCount(value):
    try:
        return max(int(value), 0)
    except (TypeError, ValueError):
        return 0


class GameStatsUD:
    notify = directNotify.newCategory('GameStatsUD')

    def __init__(self, air, refreshInterval=None):
        self.air = air
        self.lock = threading.Lock()
        self.startTime = time.time()
        self.serverVersion = ConfigVariableString('server-version', 'pirates-dev').value
        self.revision = getRevision()
        self.peakPopulation = 0
        self.peakTime = None
        self.createdDay = utcDay(self.startTime)
        self.createdToday = {'accounts': 0, 'pirates': 0}
        self.createdSinceStart = {'accounts': 0, 'pirates': 0}
        self.guildCount = None
        self.accountCount = None

        if refreshInterval is None:
            refreshInterval = ConfigVariableDouble('game-stats-refresh-interval', 60.0).value

        self.refreshTask = taskMgr.doMethodLater(refreshInterval, self.__refresh, 'game-stats-refresh')

    def delete(self):
        taskMgr.remove(self.refreshTask)

    # Counters the UberDOG keeps itself:

    def __rollDay(self, now):
        day = utcDay(now)
        if day != self.createdDay:
            self.createdDay = day
            self.createdToday = {'accounts': 0, 'pirates': 0}

    def recordCreated(self, kind):
        """Counts a new 'accounts' or 'pirates' (see ClientServicesManagerUD)."""
        with self.lock:
            self.__rollDay(time.time())
            self.createdToday[kind] += 1
            self.createdSinceStart[kind] += 1

    def recordPopulation(self, population, now=None):
        with self.lock:
            if population > self.peakPopulation:
                self.peakPopulation = population
                self.peakTime = int(now if now is not None else time.time())

    # Numbers read from the UberDOG's databases, on the main thread:

    def countGuilds(self):
        guildManager = getattr(self.air, 'guildManager', None)
        db = getattr(guildManager, 'db', None)
        return len(db.getGuildIds()) if db is not None else None

    def countAccounts(self):
        accountDB = getattr(getattr(self.air, 'csm', None), 'accountDB', None)
        dbm = getattr(accountDB, 'dbm', None)
        if dbm is None:
            return None

        # _SemiDBM has no __len__ (len(dbm) raised TypeError on every refresh,
        # leaving accountCount unset); count its keys, like GuildDB.getGuildIds.
        return len(list(dbm.keys()))

    def refresh(self):
        values = {}
        for name, counter in (('guildCount', self.countGuilds), ('accountCount', self.countAccounts)):
            try:
                values[name] = counter()
            except Exception as e:
                self.notify.warning('Could not count %s: %r' % (name, e))
                values[name] = None

        with self.lock:
            self.guildCount = values['guildCount']
            self.accountCount = values['accountCount']

        self.getStats()

    def __refresh(self, task):
        self.refresh()
        return task.again

    # The RPC's answer:

    def getStats(self, now=None):
        now = now if now is not None else time.time()
        tracker = getattr(self.air, 'districtTracker', None)
        shards = tracker.getShards() if tracker is not None else {}

        districts = []
        areas = {}
        totals = dict.fromkeys(DISTRICT_COUNTERS, 0)
        events = set()
        for channel, shard in sorted(shards.items()):
            if not isinstance(shard, dict):
                continue

            stats = shard.get('stats') if isinstance(shard.get('stats'), dict) else {}
            population = toCount(shard.get('population'))
            district = {
                'name': str(shard.get('districtName') or 'District %s' % shard.get('shardId', channel)),
                'population': population,
                'populationLimits': [toCount(limit) for limit in (shard.get('populationLimits') or [])[:2]],
                'type': SHARD_TYPE_NAMES.get(shard.get('shardType'), 'main'),
            }

            for counter in DISTRICT_COUNTERS:
                if counter in stats:
                    district[counter] = toCount(stats[counter])
                    totals[counter] += district[counter]

            for area, count in (stats.get('areas') or {}).items():
                areas[str(area)] = areas.get(str(area), 0) + toCount(count)

            for holidayId in shard.get('holidays') or []:
                events.add(getHolidayTitle(holidayId))

            districts.append(district)

        population = sum(district['population'] for district in districts)
        self.recordPopulation(population, now)
        with self.lock:
            self.__rollDay(now)
            result = {
                'serverVersion': self.serverVersion,
                'revision': self.revision,
                'startedAt': int(self.startTime),
                'uptime': int(now - self.startTime),
                'population': population,
                'peakPopulation': self.peakPopulation,
                'peakTime': self.peakTime,
                'districtCount': len(districts),
                'districts': sorted(districts, key=lambda district: district['name'].lower()),
                'areas': [{'name': name, 'population': count}
                          for name, count in sorted(areas.items(), key=lambda item: (-item[1], item[0]))],
                'events': sorted(events),
                'guilds': self.guildCount,
                'accounts': self.accountCount,
                'createdToday': dict(self.createdToday, day=self.createdDay),
                'createdSinceStart': dict(self.createdSinceStart),
            }

        result.update(totals)
        return result


@rpcservice(serviceName='gameStats')
class GameStatsService(RPCServiceUD):
    """
    Handles the live game statistics for the RPC
    """

    def getStats(self):
        """
        Summary:
            Aggregate, anonymous statistics about the whole cluster: population
            by district and area, ships, enemies, events, guilds, accounts and
            pirates created, the peak population and uptime.
        Returns:
            stats: Dictionary of statistics
        """

        return self._formatResults(stats=self.air.gameStats.getStats())
