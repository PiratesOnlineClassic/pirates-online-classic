import unittest
from types import SimpleNamespace
from unittest.mock import Mock

from tests.pirates.ship.test_ship_ai import _TaskPatchedTestCase, makeAir, makeShip, trackGameState

from pirates.ship.PlayerShipAI import PlayerShipAI


def makeAvatar(immortal=False):
    return SimpleNamespace(
        b_setHp=Mock(),
        getImmortal=lambda: immortal)


class PlayerShipSunkTests(_TaskPatchedTestCase):

    def makeSunkShip(self, crew):
        air = makeAir()
        ship = makeShip(cls=PlayerShipAI, air=air, crew=list(crew))
        ship.gameFSM = Mock()
        trackGameState(ship)
        ship.sendCrewToReturnLocation = Mock()
        air.doId2do = dict(crew)
        return ship

    def test_sunk_ship_defeats_crew_into_the_jail_flow(self):
        captain = makeAvatar()
        crewman = makeAvatar()
        ship = self.makeSunkShip({42: captain, 43: crewman})

        ship.handleShipSunk()

        self.assertEqual(ship.gameState[0], 'Sunk')
        # hp 0 enters the Death state, whose jail branch (return-island jail
        # + Vitae/groggy) handles ship-aboard avatars - no island teleport
        captain.b_setHp.assert_called_once_with(0)
        crewman.b_setHp.assert_called_once_with(0)
        ship.sendCrewToReturnLocation.assert_not_called()

    def test_immortal_crew_fall_back_to_return_location(self):
        mortal = makeAvatar()
        immortal = makeAvatar(immortal=True)
        ship = self.makeSunkShip({42: mortal, 43: immortal})

        ship.handleShipSunk()

        mortal.b_setHp.assert_called_once_with(0)
        immortal.b_setHp.assert_not_called()
        ship.sendCrewToReturnLocation.assert_called_once_with(excludeIds={42})

    def test_missing_crew_avatar_is_tolerated(self):
        captain = makeAvatar()
        ship = self.makeSunkShip({42: captain})
        ship.crew.append(999)

        ship.handleShipSunk()

        captain.b_setHp.assert_called_once_with(0)


if __name__ == '__main__':
    unittest.main()
