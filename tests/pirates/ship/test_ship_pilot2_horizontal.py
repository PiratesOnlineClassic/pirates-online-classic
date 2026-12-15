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


if __name__ == '__main__':
    unittest.main()
