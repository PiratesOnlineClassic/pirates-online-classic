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

    def test_sunk_ship_stays_sunk_when_crew_departs(self):
        # jail teleport removes the crew from the ship; the empty-crew
        # PutAway transition must not overwrite the Sunk state, or the
        # shipwright repair panel (and deploy state) lose track of it
        from unittest.mock import MagicMock
        from pirates.pirate.DistributedPlayerPirateAI import DistributedPlayerPirateAI

        avatar = MagicMock(spec=DistributedPlayerPirateAI)
        avatar.doId = 42
        avatar.getDeleteEvent.return_value = 'distObjDelete-42'
        ship = self.makeSunkShip({42: avatar})
        ship.parentId = 0
        ship.cr = ship.air
        ship.gameFSM.getCurrentOrNextState.return_value = 'Sunk'
        ship.gameState = ['Sunk', 0, 0]
        ship.b_setGameState = Mock(side_effect=lambda *a: ship.gameState.__setitem__(0, a[0]))
        ship.b_setDeploy = Mock()
        ship.b_setLocation = Mock()
        ship.air.worldGridManager = Mock()
        ship.clientControllerDoId = 42
        ship.releaseWheel = Mock()

        ship._playerDeparted(avatar)

        self.assertEqual(ship.gameState[0], 'Sunk')
        ship.b_setDeploy.assert_not_called()
        ship.b_setLocation.assert_not_called()
        # every other departure cleanup still runs for a sunk ship...
        self.assertNotIn(42, ship.crew)
        ship.releaseWheel.assert_called_once_with(42)
        avatar.b_setShipId.assert_called_once_with(0)
        avatar.b_setActiveShipId.assert_called_once_with(0)
        avatar.b_setCrewShipId.assert_called_once_with(0)
        ship.air.worldGridManager.clearAvatarInterest.assert_called_once()

    def test_missing_crew_avatar_is_tolerated(self):
        captain = makeAvatar()
        ship = self.makeSunkShip({42: captain})
        ship.crew.append(999)

        ship.handleShipSunk()

        captain.b_setHp.assert_called_once_with(0)


if __name__ == '__main__':
    unittest.main()
