import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch

from pirates.distributed import DistrictTrackerAI as ai
from pirates.distributed import DistrictTrackerUD as ud


class DistrictStatusTests(unittest.TestCase):

    def setUp(self):
        self.air = SimpleNamespace(netMessenger=Mock(), ourChannel=401000000, doId2do={},
                                   populationTracker=Mock(), distributedDistrict=Mock(), newsManager=Mock())
        self.air.populationTracker.getShardId.return_value = 401000000
        self.air.populationTracker.getPopulation.return_value = 3
        self.air.populationTracker.getPopLimits.return_value = [100, 300]
        self.air.distributedDistrict.getName.return_value = 'Abassa'
        self.air.distributedDistrict.getShardType.return_value = 1
        self.air.newsManager.holidayList = {}

    def test_heartbeats_resend_current_population(self):
        with patch.object(ai, 'taskMgr') as tasks:
            tracker = ai.DistrictTrackerAI(self.air)
            tasks.doMethodLater.assert_called_once_with(15, tracker.sendHeartbeat, 'district-status-401000000')
            self.air.populationTracker.getPopulation.return_value = 7
            self.assertEqual(tracker.sendHeartbeat(SimpleNamespace(again='again')), 'again')
            status = self.air.netMessenger.send.call_args[0][1][1]
            self.assertEqual(status['population'], 7)
            self.assertEqual(status['stats']['areas'], {})
            tracker.delete()
            tasks.remove.assert_called_once_with(tracker.statusTask)
            self.air.netMessenger.ignoreAll.assert_called_once_with(tracker)

    def test_snapshot_is_copied_and_expired_districts_disappear(self):
        tracker = ud.DistrictTrackerUD(self.air)
        with patch.object(ud.time, 'monotonic', return_value=100):
            tracker.handleDistrictStatus(401000000, {'population': 3, 'populationLimits': [100, 300]})
            snapshot = tracker.getShards()
        snapshot[401000000]['populationLimits'][0] = 0
        with patch.object(ud.time, 'monotonic', return_value=159):
            self.assertEqual(tracker.getShards()[401000000]['populationLimits'], [100, 300])
        with patch.object(ud.time, 'monotonic', return_value=160):
            self.assertEqual(tracker.getShards(), {})

    def test_live_heartbeats_and_disconnects_update_status(self):
        tracker = ud.DistrictTrackerUD(self.air)
        with patch.object(ud.time, 'monotonic', return_value=100):
            tracker.handleDistrictStatus(1, {'population': 3})
        with patch.object(ud.time, 'monotonic', return_value=150):
            tracker.handleDistrictStatus(1, {'population': 8})
        with patch.object(ud.time, 'monotonic', return_value=170):
            self.assertEqual(tracker.getShards()[1]['population'], 8)
        tracker.handleDistrictGone(1, 401000000)
        self.assertEqual(tracker.getShards(), {})
