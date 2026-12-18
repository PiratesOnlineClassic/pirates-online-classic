import unittest
import builtins

from direct.showbase.ShowBase import ShowBase

if not hasattr(builtins, 'base'):
    ShowBase(windowType='none')

from pirates.world.ZoneLOD import ZoneLOD


class RecordingZone(ZoneLOD):
    def __init__(self):
        ZoneLOD.__init__(self, lambda name: name, [1, 2, 3, 4])
        self.innerSphere = 0
        self.outerSphere = 3
        self.lastZoneLevel = 4
        self.numSpheres = 4
        self.name = 'test-zone'
        self.loaded = []
        self.unloaded = []

    def loadZoneLevel(self, level):
        self.loaded.append(level)

    def unloadZoneLevel(self, level):
        self.unloaded.append(level)

    def setCollLevel(self, level):
        pass


class ZoneLODTransitionTests(unittest.TestCase):
    def test_outer_to_island_teleport_runs_every_zone_hook(self):
        zone = RecordingZone()
        zone.setZoneLevel(0)
        self.assertEqual(zone.loaded, [3, 2, 1, 0])

    def test_island_to_outer_teleport_runs_every_zone_hook(self):
        zone = RecordingZone()
        zone.lastZoneLevel = 0
        zone.setZoneLevel(4)
        self.assertEqual(zone.unloaded, [0, 1, 2, 3])

    def test_normal_sailing_transitions_keep_each_level(self):
        zone = RecordingZone()
        zone.lastZoneLevel = 4
        zone.setZoneLevel(3)
        zone.setZoneLevel(2)
        zone.setZoneLevel(1)
        zone.setZoneLevel(0)
        self.assertEqual(zone.loaded, [3, 2, 1, 0])

    def test_reentrant_child_arrival_does_not_reload_level_zero(self):
        zone = RecordingZone()
        zone.lastZoneLevel = 4

        def loadZoneLevel(level):
            zone.loaded.append(level)
            if level == 0:
                # Island load enters the game area, whose child-arrival hook
                # also ensures the local pirate is at level zero.
                zone.setZoneLevel(0)

        zone.loadZoneLevel = loadZoneLevel
        zone.setZoneLevel(0)

        self.assertEqual(zone.loaded, [3, 2, 1, 0])
        self.assertEqual(zone.loaded.count(0), 1)
        self.assertEqual(zone.unloaded, [])
        self.assertEqual(zone.lastZoneLevel, 0)


if __name__ == '__main__':
    unittest.main()
