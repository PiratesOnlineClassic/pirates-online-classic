import unittest
from unittest.mock import Mock, patch

from panda3d.core import BitMask32, NodePath, Vec3

from tests.pirates.ship.test_ship_ai import _TaskPatchedTestCase

from pirates.ship import ShipPilot2 as shipPilotModule
from pirates.ship.ShipPilot2 import ShipPilot2


class ShipPilotHorizontalPusherTests(_TaskPatchedTestCase):
    """The bow/stern pusher must resolve contacts horizontally only:
    in full 3D, slanted lower-hull plates push the ship *down*, and
    nothing restored Z, submerging the deck on sustained contact.

    A fake handler is injected because this Panda build asserts in
    addCollider for non-ActorNode targets (the game build does not)."""

    def test_pusher_is_horizontal(self):
        handler = Mock()
        pilot = ShipPilot2.__new__(ShipPilot2)

        class FakeShip(NodePath):
            pass

        pilot.avatarNodePath = FakeShip('ship')
        pilot.avatarNodePath.transNode = pilot.avatarNodePath.attachNewNode('transNode')
        pilot.useBowSternSpheres = True
        pilot.frontSphereOffset = 31.5
        pilot.backSphereOffset = -73.5
        pilot.useOneSphere = False

        with patch.object(shipPilotModule, 'PhysicsCollisionHandler', return_value=handler):
            pilot.setupSphere(BitMask32.allOn(), 1.4)

        handler.setHorizontal.assert_called_once_with(True)

    def test_vertical_position_and_velocity_are_corrected(self):
        pilot = ShipPilot2.__new__(ShipPilot2)
        physObject = Mock()
        physObject.getVelocity.return_value = Vec3(3.0, -2.0, -4.5)
        physObject.getPosition.return_value = Vec3(10.0, 20.0, -7.25)

        pilot.discardVerticalDrift(physObject)

        physObject.setVelocity.assert_called_once_with(Vec3(3.0, -2.0, 0.0))
        physObject.setPosition.assert_called_once_with(Vec3(10.0, 20.0, 0.0))

    def test_no_vertical_drift_is_left_untouched(self):
        pilot = ShipPilot2.__new__(ShipPilot2)
        physObject = Mock()
        physObject.getVelocity.return_value = Vec3(3.0, -2.0, 0.0)
        physObject.getPosition.return_value = Vec3(10.0, 20.0, 0.0)

        pilot.discardVerticalDrift(physObject)

        physObject.setVelocity.assert_not_called()
        physObject.setPosition.assert_not_called()

    def test_vertical_correction_does_not_move_the_ship_node(self):
        # Sinking animates the ship's root child; the steering
        # correction must not move the avatar node path itself.
        pilot = ShipPilot2.__new__(ShipPilot2)
        pilot.avatarNodePath = NodePath('ship')
        pilot.avatarNodePath.setPos(1.0, 2.0, -50.0)
        physObject = Mock()
        physObject.getVelocity.return_value = Vec3(0.0, 0.0, -1.0)
        physObject.getPosition.return_value = Vec3(1.0, 2.0, -1.0)

        pilot.discardVerticalDrift(physObject)

        self.assertEqual(pilot.avatarNodePath.getPos(), Vec3(1.0, 2.0, -50.0))

    def test_setup_physics_replaces_previous_bow_stern_colliders(self):
        # Taking the wheel calls setupPhysics twice (setClientController and
        # controlManager.use). The first bow/stern colliders must be removed
        # from cTrav and detached from the ship so they cannot fire stale
        # exit events after the player leaves the ship.
        class FakeTraverser:
            def __init__(self):
                self.colliders = []

            def addCollider(self, nodePath, handler):
                self.colliders.append((nodePath, handler))

            def removeCollider(self, nodePath):
                self.colliders = [c for c in self.colliders if c[0] != nodePath]

        class FakeShip(NodePath):
            pass

        ship = FakeShip('ship')
        ship.transNode = ship.attachNewNode('transNode')
        cTrav = FakeTraverser()

        pilot = ShipPilot2.__new__(ShipPilot2)
        pilot.useBowSternSpheres = True
        pilot.useOneSphere = False
        pilot.useDSSolid = False
        pilot.useHeightRay = False
        pilot.collisionsActive = 0
        pilot.ship = None
        pilot.cTrav = cTrav
        pilot.avatarRadius = 1.4
        pilot.frontSphereOffset = 31.5
        pilot.backSphereOffset = -73.5
        pilot.wallBitmask = BitMask32.bit(8)
        pilot.floorBitmask = BitMask32.allOff()

        with patch.object(shipPilotModule, 'PhysicsCollisionHandler', side_effect=lambda: Mock()), \
                patch.object(pilot, 'oneTimeCollide'):
            pilot.setupPhysics(ship)
            firstBow = pilot.cBowSphereNodePath
            firstStern = pilot.cSternSphereNodePath
            self.assertEqual(len(cTrav.colliders), 2)

            pilot.setupPhysics(ship)
            self.assertEqual(len(cTrav.colliders), 2)
            self.assertTrue(firstBow.isEmpty())
            self.assertTrue(firstStern.isEmpty())
            self.assertNotIn(firstBow, [c[0] for c in cTrav.colliders])
            self.assertNotIn(firstStern, [c[0] for c in cTrav.colliders])
            self.assertEqual(len(ship.findAllMatches('**/SP.cBowSphereNode')), 1)
            self.assertEqual(len(ship.findAllMatches('**/SP.cSternSphereNode')), 1)

            pilot.setCollisionsActive(0)
            self.assertEqual(cTrav.colliders, [])

            pilot.takedownPhysics()
            self.assertEqual(len(ship.findAllMatches('**/SP.cBowSphereNode')), 0)
            self.assertEqual(len(ship.findAllMatches('**/SP.cSternSphereNode')), 0)


if __name__ == '__main__':
    unittest.main()
