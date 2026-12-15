import json
import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch

from pirates.distributed import DistrictStatsAI as stats
from pirates.distributed import DistrictTrackerUD as trackerUD
from pirates.uberdog import GameStatsUD as gameStats


def fakeClass(name, *bases):
    return type(name, bases or (object,), {})


DistributedGameAreaAI = fakeClass('DistributedGameAreaAI')
DistributedIslandAI = fakeClass('DistributedIslandAI', DistributedGameAreaAI)
DistributedGAInteriorAI = fakeClass('DistributedGAInteriorAI', DistributedGameAreaAI)
DistributedOceanGridAI = fakeClass('DistributedOceanGridAI')
DistributedBuildingDoorAI = fakeClass('DistributedBuildingDoorAI')
DistributedPlayerPirateAI = fakeClass('DistributedPlayerPirateAI')
DistributedBattleNPCAI = fakeClass('DistributedBattleNPCAI')
DistributedNPCSkeletonAI = fakeClass('DistributedNPCSkeletonAI', DistributedBattleNPCAI)
DistributedNPCTownfolkAI = fakeClass('DistributedNPCTownfolkAI', DistributedBattleNPCAI)


def make(cls, doId, parentId=None, **attributes):
    obj = cls()
    obj.doId = doId
    obj.parentId = parentId
    for name, value in attributes.items():
        setattr(obj, name, value)

    return obj


def withState(obj, state):
    obj.getGameState = lambda: state
    return obj


class FakeShip(object):

    def __init__(self, state, empty=False):
        self.state = state
        self.empty = empty

    def getCurrentGameState(self):
        return self.state

    def isEmpty(self):
        return self.empty


class DistrictStatsAITests(unittest.TestCase):

    def makeAir(self):
        ocean = make(DistributedOceanGridAI, 10)
        island = make(DistributedIslandAI, 11, 10, getLocalizerName=lambda: 'Tortuga')
        door = make(DistributedBuildingDoorAI, 12, 11)
        tavern = make(DistributedGAInteriorAI, 13, 1, exteriorFrontDoor=door, getLocalizerName=lambda: 'Faithful Bride')
        cave = make(DistributedGameAreaAI, 14, 1, getLocalizerName=lambda: 'Thieves Den')
        objects = [ocean, island, door, tavern, cave,
                   withState(make(DistributedPlayerPirateAI, 100000001, 11), 'LandRoam'),
                   withState(make(DistributedPlayerPirateAI, 100000002, 13), 'Battle'),
                   withState(make(DistributedPlayerPirateAI, 100000003, 10), 'LandRoam'),
                   withState(make(DistributedPlayerPirateAI, 100000004, 14), 'LandRoam'),
                   withState(make(DistributedPlayerPirateAI, 100000005, None), 'Off'),
                   withState(make(DistributedNPCSkeletonAI, 20, 11), 'Battle'),
                   withState(make(DistributedNPCSkeletonAI, 21, 11), 'Patrol'),
                   withState(make(DistributedNPCSkeletonAI, 22, 11), 'Death'),
                   withState(make(DistributedNPCTownfolkAI, 23, 11), 'Idle')]
        shipManager = Mock()
        shipManager.getPlayerShips.return_value = [FakeShip('Docked'), FakeShip('ClientSteering'),
                                                   FakeShip('Adrift'), FakeShip('PutAway'), FakeShip('Docked', empty=True)]
        shipManager.getShips.return_value = [FakeShip('Patrol'), FakeShip('Patrol'), FakeShip('Patrol', empty=True)]
        shipManager.getFlagships.return_value = [FakeShip('Patrol')]
        return SimpleNamespace(doId2do={obj.doId: obj for obj in objects}, shipManager=shipManager)

    def test_collects_anonymous_district_counts(self):
        result = stats.collectDistrictStats(self.makeAir())
        self.assertEqual(result, {
            'areas': {'Tortuga': 2, 'At Sea': 1, 'Thieves Den': 1, 'Elsewhere': 1},
            'playersInCombat': 1,
            'enemies': 2,
            'enemiesInCombat': 1,
            'playerShips': 3,
            'playerShipsDocked': 1,
            'playerShipsAtSea': 2,
            'npcShips': 2,
            'flagships': 1,
        })
        self.assertNotIn('100000001', json.dumps(result))

    def test_a_failing_collector_keeps_the_others(self):
        air = self.makeAir()
        air.shipManager.getPlayerShips.side_effect = RuntimeError('boom')
        result = stats.collectDistrictStats(air)
        self.assertEqual(result['enemies'], 2)
        self.assertNotIn('playerShips', result)
        self.assertEqual(stats.collectDistrictStats(SimpleNamespace()), {})


class GameStatsUDTests(unittest.TestCase):

    def setUp(self):
        self.taskMgr = patch.object(gameStats, 'taskMgr').start()
        patch.object(gameStats, 'getRevision', return_value='abc1234').start()
        self.addCleanup(patch.stopall)
        self.air = SimpleNamespace(netMessenger=Mock())
        self.air.districtTracker = trackerUD.DistrictTrackerUD(self.air)
        self.stats = gameStats.GameStatsUD(self.air, refreshInterval=60)
        self.air.gameStats = self.stats

    def report(self, channel, population, **extra):
        status = {'shardId': channel, 'shardType': 1, 'districtName': 'District %d' % channel,
                  'population': population, 'populationLimits': [100, 300], 'holidays': []}
        status.update(extra)
        self.air.districtTracker.handleDistrictStatus(channel, status)

    def test_count_accounts_counts_semidbm_keys(self):
        class NoLenDBM:
            # like _SemiDBM: usable via keys(), but len() raises TypeError
            def keys(self):
                return ['Glare', 'dev']

            def __len__(self):
                raise TypeError("object of type '_SemiDBM' has no len()")

        self.air.csm = SimpleNamespace(accountDB=SimpleNamespace(dbm=NoLenDBM()))
        self.assertEqual(self.stats.countAccounts(), 2)

        self.air.csm = SimpleNamespace()
        self.assertIsNone(self.stats.countAccounts())

    def test_aggregates_districts(self):
        self.report(1, 5, districtName='Abassa', holidays=[14, 1], stats={
            'areas': {'Tortuga': 3, 'At Sea': 2}, 'playerShips': 2, 'playerShipsDocked': 1,
            'playerShipsAtSea': 1, 'npcShips': 10, 'flagships': 1, 'enemies': 40, 'enemiesInCombat': 3,
            'playersInCombat': 2})
        self.report(2, 4, districtName='Cortola', shardType=3, holidays=[14], stats={
            'areas': {'Tortuga': 1, 'Port Royal': 3}, 'playerShips': 1, 'npcShips': 'bad'})
        # an AI from before the statistics, or a district that couldn't collect them:
        self.report(3, 1, districtName='Bilgewater')
        result = self.stats.getStats(now=self.stats.startTime + 90)

        self.assertEqual(result['population'], 10)
        self.assertEqual(result['districtCount'], 3)
        self.assertEqual([d['name'] for d in result['districts']], ['Abassa', 'Bilgewater', 'Cortola'])
        self.assertEqual(result['districts'][2]['type'], 'welcome')
        self.assertEqual(result['districts'][0]['npcShips'], 10)
        self.assertNotIn('npcShips', result['districts'][1])
        self.assertEqual(result['areas'], [{'name': 'Tortuga', 'population': 4},
                                           {'name': 'Port Royal', 'population': 3},
                                           {'name': 'At Sea', 'population': 2}])
        self.assertEqual((result['playerShips'], result['playerShipsAtSea'], result['npcShips']), (3, 1, 10))
        self.assertEqual((result['enemies'], result['enemiesInCombat'], result['playersInCombat']), (40, 3, 2))
        self.assertEqual(result['events'], ['Double Gold Holiday All', 'Double XP Holiday All'])
        self.assertEqual(result['uptime'], 90)
        self.assertEqual(result['revision'], 'abc1234')
        self.assertEqual(result['peakPopulation'], 10)

    def test_peak_survives_districts_going_down(self):
        self.report(1, 7)
        self.report(2, 6)
        self.air.districtTracker.handleDistrictGone(2, 2)
        result = self.stats.getStats()
        self.assertEqual((result['population'], result['peakPopulation']), (7, 13))
        self.assertIsNotNone(result['peakTime'])

    def test_created_counters_roll_over_each_day(self):
        with patch.object(gameStats.time, 'time', return_value=86400 * 100 + 10):
            self.stats.createdDay = gameStats.utcDay()
            self.stats.recordCreated('accounts')
            self.stats.recordCreated('pirates')
            self.stats.recordCreated('pirates')
        result = self.stats.getStats(now=86400 * 100 + 20)
        self.assertEqual(result['createdToday'], {'accounts': 1, 'pirates': 2, 'day': '1970-04-11'})
        result = self.stats.getStats(now=86400 * 101 + 20)
        self.assertEqual(result['createdToday'], {'accounts': 0, 'pirates': 0, 'day': '1970-04-12'})
        self.assertEqual(result['createdSinceStart'], {'accounts': 1, 'pirates': 2})

    def test_refresh_counts_guilds_and_accounts_and_survives_failures(self):
        self.air.guildManager = SimpleNamespace(db=Mock())
        self.air.guildManager.db.getGuildIds.return_value = [1, 2, 5]
        self.air.csm = SimpleNamespace(accountDB=SimpleNamespace(dbm={'a': '1', 'b': '2'}))
        self.stats.refresh()
        result = self.stats.getStats()
        self.assertEqual((result['guilds'], result['accounts']), (3, 2))

        self.air.guildManager.db.getGuildIds.side_effect = OSError('locked')
        self.stats.refresh()
        result = self.stats.getStats()
        self.assertEqual((result['guilds'], result['accounts']), (None, 2))

    def test_rpc_returns_json_without_districts(self):
        service = gameStats.GameStatsService(self.air)
        response = json.loads(service.getStats())
        self.assertEqual(response['code'], 200)
        self.assertEqual(response['stats']['population'], 0)
        self.assertEqual(response['stats']['districts'], [])
        self.taskMgr.doMethodLater.assert_called_once()


if __name__ == '__main__':
    unittest.main()
