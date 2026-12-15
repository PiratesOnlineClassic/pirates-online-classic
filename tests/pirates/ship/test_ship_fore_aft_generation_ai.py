import builtins
import unittest
from unittest.mock import MagicMock, Mock, patch

from panda3d.core import NodePath

from tests.pirates.ship.test_ship_ai import _TaskPatchedTestCase, makeAir

from pirates.ship import ShipGlobals
from pirates.ship import DistributedShipAI as shipModule
from pirates.ship.DistributedShipAI import DistributedShipAI
def fakePart(kind):
    part = MagicMock(name=kind)
    part._partKind = kind
    return part


class ForeAftGenerationTests(_TaskPatchedTestCase):
    """NPC ship generation must create foremast/aftmast (posIndex 3/4) and
    their sails: DistributedShipAI used to loop only positions 0-2."""

    def generateNpcShip(self, shipClass):
        ship = DistributedShipAI.__new__(DistributedShipAI)
        ship.air = makeAir()
        ship.doId = 4242
        ship.shipClass = shipClass
        ship.npcShip = 1
        ship.masts = []
        ship.sails = []
        ship.cannons = []
        ship.cabin = None
        ship.hull = None
        ship.generateChildWithRequired = Mock()

        created = []

        def factory(kind):
            def make(air):
                part = fakePart(kind)
                created.append(part)
                return part
            return make

        patches = [
            patch.object(shipModule.DistributedMovingObjectAI, 'announceGenerate',
                         lambda self: None, create=True),
            patch.object(shipModule.DistributedCharterableObjectAI, 'announceGenerate',
                         lambda self: None, create=True),
            patch.object(shipModule, 'DistributedHullAI', Mock(side_effect=factory('hull'))),
            patch.object(shipModule, 'DistributedMastAI', Mock(side_effect=factory('mast'))),
            patch.object(shipModule, 'DistributedCabinAI', Mock(side_effect=factory('cabin'))),
            patch.object(shipModule, 'DistributedSailAI', Mock(side_effect=factory('sail'))),
            patch.object(shipModule, 'DistributedShipCannonAI', Mock(side_effect=factory('cannon'))),
            patch.object(shipModule, 'DistributedTutorialShipCannonAI', Mock(side_effect=factory('cannon'))),
            patch.object(shipModule, 'DistributedShipBroadsideAI', Mock(side_effect=factory('broadside'))),
            patch.object(shipModule, 'DistributedSteeringWheelAI', Mock(side_effect=factory('wheel'))),
        ]
        for item in patches:
            item.start()
            self.addCleanup(item.stop)

        ship.announceGenerate()
        return ship, created

    @staticmethod
    def setterValues(part, method):
        return [args[0] for name, args, kwargs in part.mock_calls
                if name == method and args]

    def test_sloop_generates_foremast_and_foresail(self):
        ship, created = self.generateNpcShip(ShipGlobals.INTERCEPTORL1)
        masts = [p for p in created if p._partKind == 'mast']
        sails = [p for p in created if p._partKind == 'sail']

        self.assertEqual([self.setterValues(m, 'setPosIndex') for m in masts], [[0], [3]])
        # setMastType is sent explicitly and again via the config loop
        self.assertEqual([self.setterValues(m, 'setMastType')[-1:] for m in masts], [[7], [11]])
        self.assertEqual(len(sails), 3)
        self.assertEqual(
            [(self.setterValues(s, 'setMastPosIndex'), self.setterValues(s, 'setPosIndex'))
             for s in sails],
            [([0], [0]), ([0], [1]), ([3], [0])])

    def test_warship_l3_generates_all_masts_and_sails(self):
        ship, created = self.generateNpcShip(ShipGlobals.WARSHIPL3)
        masts = [p for p in created if p._partKind == 'mast']
        sails = [p for p in created if p._partKind == 'sail']

        self.assertEqual([self.setterValues(m, 'setPosIndex') for m in masts],
                         [[0], [1], [3], [4]])
        # foresail list is [0, FORE, FORE]: the zero tier is not a sail,
        # and the two real foresails keep posIndex 1 and 2
        fore = [s for s in sails if self.setterValues(s, 'setMastPosIndex') == [3]]
        self.assertEqual([self.setterValues(s, 'setPosIndex') for s in fore], [[1], [2]])
        self.assertEqual(len(sails), 9)

    def test_every_class_generates_its_documented_components(self):
        for shipClass in range(0, 220):
            config = ShipGlobals.getShipConfigAll(shipClass)
            if not config or ShipGlobals.getHullStats(shipClass) is None:
                # model-only classes (e.g. dinghy) never take the NPC path
                continue

            ship, created = self.generateNpcShip(shipClass)
            masts = [p for p in created if p._partKind == 'mast']
            sails = [p for p in created if p._partKind == 'sail']

            expectedMasts = [i for i, key in enumerate(
                ('setMastConfig1', 'setMastConfig2', 'setMastConfig3',
                 'setForemastConfig', 'setAftmastConfig'))
                if config.get(key, 0)]
            self.assertEqual(
                [self.setterValues(m, 'setPosIndex') for m in masts],
                [[i] for i in expectedMasts], shipClass)

            expectedSails = []
            for mastIndex, key in enumerate(
                    ('setSailConfig1', 'setSailConfig2', 'setSailConfig3',
                     'setForesailConfig', 'setAftsailConfig')):
                for sailIndex, sailType in enumerate(config.get(key, [])):
                    if sailType:
                        expectedSails.append((mastIndex, sailIndex))
            self.assertEqual(
                [(self.setterValues(s, 'setMastPosIndex')[0],
                  self.setterValues(s, 'setPosIndex')[0]) for s in sails],
                expectedSails, shipClass)


if __name__ == '__main__':
    unittest.main()
