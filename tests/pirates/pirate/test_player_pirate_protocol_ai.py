import unittest
from types import SimpleNamespace
from unittest.mock import Mock

# reuse the player harness (and its WeaponGlobals fallback / ShowBase)
from tests.pirates.pirate.test_player_pirate_ai import makePlayer

from pirates.pirate import TitleGlobals
from pirates.uberdog.UberDogGlobals import InventoryType
from pirates.uberdog import InventoryInit
from pirates.uberdog.DistributedInventoryBase import DistributedInventoryBase
from pirates.uberdog.PirateInventoryAI import PirateInventoryAI

from pirates.npc.DistributedNPCTownfolkAI import DistributedNPCTownfolkAI
from pirates.piratesbase import PiratesGlobals
from pirates.reputation import ReputationGlobals
from pirates.quest.QuestConstants import LocationIds
from pirates.ship import ShipGlobals

PORT_ROYAL = LocationIds.PORT_ROYAL_ISLAND
FORT_CHARLES = LocationIds.PORT_ROYAL_FORT_CHARLES


class BadgeIconTests(unittest.TestCase):

    def makePlayer(self, infamy=0):
        player = makePlayer(stacks={InventoryType.PVPTotalInfamyLand: infamy})
        player.badgeIcon = (-1, -1)
        player.shipBadgeIcon = (-1, -1)
        return player

    def test_earned_title_rank_is_worn(self):
        player = self.makePlayer(infamy=TitleGlobals.RenownBreakpointsLand[2])
        player.requestBadgeIcon(TitleGlobals.LandPVPTitle, 2)
        self.assertEqual(player.getBadgeIcon(), (TitleGlobals.LandPVPTitle, 2))
        player.sendUpdate.assert_called_once_with('setBadgeIcon', [TitleGlobals.LandPVPTitle, 2])

    def test_unearned_title_rank_is_refused(self):
        player = self.makePlayer(infamy=TitleGlobals.RenownBreakpointsLand[1])
        player.requestBadgeIcon(TitleGlobals.LandPVPTitle, 3)
        self.assertEqual(player.getBadgeIcon(), (-1, -1))
        player.sendUpdate.assert_not_called()
        player.air.logPotentialHacker.assert_called_once()

    def test_badge_is_taken_off(self):
        player = self.makePlayer()
        player.badgeIcon = (TitleGlobals.LandPVPTitle, 1)
        player.requestBadgeIcon(-1, -1)
        self.assertEqual(player.getBadgeIcon(), (-1, -1))

    def test_unknown_title_is_refused(self):
        player = self.makePlayer()
        player.requestShipBadgeIcon(99, 0)
        self.assertEqual(player.getShipBadgeIcon(), (-1, -1))
        player.sendUpdate.assert_not_called()

    def test_other_avatars_cannot_set_the_badge(self):
        player = self.makePlayer(infamy=TitleGlobals.RenownBreakpointsLand[2])
        player.air.getAvatarIdFromSender.return_value = player.doId + 1
        player.requestBadgeIcon(TitleGlobals.LandPVPTitle, 1)
        self.assertEqual(player.getBadgeIcon(), (-1, -1))

    def test_founder_badge_requires_server_founder_status(self):
        player = self.makePlayer()
        player.b_setFounder(False)
        player.sendUpdate.reset_mock()
        player.requestBadgeIcon(TitleGlobals.FounderTitle, 1)
        self.assertEqual(player.getBadgeIcon(), (-1, -1))
        player.sendUpdate.assert_not_called()

        player.b_setFounder(True)
        player.sendUpdate.reset_mock()
        player.requestBadgeIcon(TitleGlobals.FounderTitle, 1)
        self.assertEqual(player.getBadgeIcon(), (TitleGlobals.FounderTitle, 1))
        player.sendUpdate.assert_called_once_with('setBadgeIcon', [TitleGlobals.FounderTitle, 1])

        player.b_setFounder(False)
        player.sendUpdate.reset_mock()
        player.requestShipBadgeIcon(TitleGlobals.FounderTitle, 1)
        self.assertEqual(player.getShipBadgeIcon(), (-1, -1))
        player.sendUpdate.assert_not_called()

    def test_ship_badge_updates_only_the_captains_active_ship(self):
        from panda3d.core import NodePath
        from pirates.ship.PlayerShipAI import PlayerShipAI

        player = self.makePlayer(infamy=TitleGlobals.RenownBreakpointsLand[2])
        player.activeShipId = player.crewShipId = 200
        ship = PlayerShipAI.__new__(PlayerShipAI)
        NodePath.__init__(ship, 'ship')
        ship.captainId = player.doId
        ship.badge = [-1, -1]
        ship.sendUpdate = Mock()
        player.air.doId2do = {200: ship}

        player.requestShipBadgeIcon(TitleGlobals.LandPVPTitle, 2)
        self.assertEqual(ship.getBadge(), [TitleGlobals.LandPVPTitle, 2])
        ship.sendUpdate.assert_called_once_with('setBadge', [TitleGlobals.LandPVPTitle, 2])

        ship.captainId = player.doId + 1
        ship.sendUpdate.reset_mock()
        player.requestShipBadgeIcon(-1, -1)
        ship.sendUpdate.assert_not_called()

        player.activeShipId = 300
        player.crewShipId = 0
        player.air.doId2do[300] = object()
        player.requestShipBadgeIcon(TitleGlobals.LandPVPTitle, 2)

    def test_deployed_ship_inherits_its_captains_selected_badge(self):
        from panda3d.core import NodePath
        from pirates.ship.PlayerShipAI import PlayerShipAI

        player = self.makePlayer()
        player.shipBadgeIcon = (TitleGlobals.ShipPVPTitle, 2)
        ship = PlayerShipAI.__new__(PlayerShipAI)
        NodePath.__init__(ship, 'ship')
        ship.captainId = 0
        ship.badge = [-1, -1]
        ship.air = SimpleNamespace(doId2do={player.doId: player})
        ship.isGenerated = Mock(return_value=True)
        ship.sendUpdate = Mock()
        ship.accept = Mock()
        ship.ignore = Mock()
        ship.updateBandId = Mock()

        ship.setCaptainId(player.doId)
        self.assertEqual(ship.getBadge(), [TitleGlobals.ShipPVPTitle, 2])
        ship.sendUpdate.assert_called_once_with('setBadge', [TitleGlobals.ShipPVPTitle, 2])

        ship.isGenerated.return_value = False
        ship.sendUpdate.reset_mock()
        ship.setCaptainId(0)
        self.assertEqual(ship.getBadge(), [-1, -1])
        ship.sendUpdate.assert_not_called()


class AreaSphereTests(unittest.TestCase):

    def makePlayer(self):
        player = makePlayer()
        player.areaSphereStack = []
        return player

    def test_entering_a_location_echoes_it(self):
        player = self.makePlayer()
        player.enterAreaSphere(FORT_CHARLES, PORT_ROYAL)
        player.sendUpdateToAvatarId.assert_called_once_with(player.doId, 'locationChange', [FORT_CHARLES])
        self.assertEqual(player.getAreaSphereUid(), FORT_CHARLES)

    def test_leaving_a_location_returns_to_the_area(self):
        player = self.makePlayer()
        player.enterAreaSphere(FORT_CHARLES, PORT_ROYAL)
        player.leaveAreaSphere(FORT_CHARLES, PORT_ROYAL)
        player.sendUpdateToAvatarId.assert_called_with(player.doId, 'locationChange', [PORT_ROYAL])
        self.assertEqual(player.getAreaSphereUid(), '')

    def test_leaving_a_location_never_entered_is_ignored(self):
        player = self.makePlayer()
        player.leaveAreaSphere(FORT_CHARLES, PORT_ROYAL)
        player.sendUpdateToAvatarId.assert_not_called()

    def test_unknown_locations_are_ignored(self):
        player = self.makePlayer()
        player.enterAreaSphere('not-a-location', PORT_ROYAL)
        player.sendUpdateToAvatarId.assert_not_called()


class TownfolkTutorialTests(unittest.TestCase):

    def makeNpc(self, avatar, senderId=None):
        npc = DistributedNPCTownfolkAI.__new__(DistributedNPCTownfolkAI)
        npc.tutorialShipAvIds = set()
        npc.air = SimpleNamespace(
            getAvatarIdFromSender=Mock(return_value=avatar.doId if senderId is None else senderId),
            doId2do={avatar.doId: avatar}, logPotentialHacker=Mock(),
            tradeMgr=Mock(), shipLoader=Mock())
        return npc

    def makeAvatar(self, tutorial, reputation=0, ships=()):
        inventory = Mock(getReputation=Mock(return_value=reputation),
                         getShipDoIdList=Mock(return_value=list(ships)))
        avatar = SimpleNamespace(doId=100, getTutorial=lambda: tutorial, getInventory=lambda: inventory,
                                 constructedShipDoId=0)
        avatar.getConstructedShipDoId = lambda: avatar.constructedShipDoId
        avatar.setConstructedShipDoId = lambda shipId: setattr(avatar, 'constructedShipDoId', shipId)
        avatar.uniqueName = lambda name: '%s-%d' % (name, avatar.doId)
        return avatar

    def listenForShip(self):
        from direct.showbase.MessengerGlobal import messenger
        heard = []
        listener = SimpleNamespace()
        messenger.accept('tutorialShipConstructed-100', listener, lambda: heard.append(True), [], 0)
        self.addCleanup(messenger.ignore, 'tutorialShipConstructed-100', listener)
        return heard

    def test_cutlass_is_leveled_up(self):
        avatar = self.makeAvatar(PiratesGlobals.TUT_GOT_CUTLASS - 1)
        npc = self.makeNpc(avatar)
        npc.levelUpCutlass(avatar.doId)
        npc.air.tradeMgr.createTrade.return_value.giveReputation.assert_called_once_with(
            InventoryType.CutlassRep, ReputationGlobals.getTotalReputation(InventoryType.CutlassRep, 2))

    def test_sword_lesson_unlocks_sweep_before_spending_its_point(self):
        avatar = makePlayer()
        avatar.tutorial = PiratesGlobals.TUT_GOT_CUTLASS - 1
        npc = self.makeNpc(avatar)
        npc.air.questMgr = Mock()
        npc.air.questMgr.hasQuest.return_value = False
        inventory = PirateInventoryAI.__new__(PirateInventoryAI)
        DistributedInventoryBase.__init__(inventory, None)
        inventory.ownerId = avatar.doId
        inventory.air = npc.air
        inventory.stackLimits = dict(InventoryInit.StackLimits)
        inventory.sendUpdateToAvatarId = Mock()
        inventory.persistField = Mock()
        avatar.inventory = inventory
        trade = npc.air.tradeMgr.createTrade.return_value
        trade.giveReputation.side_effect = lambda repId, amount: inventory.setReputation(
            repId, inventory.getReputation(repId) + amount)

        npc.swordTutorialPt1(avatar.doId)
        self.assertEqual(inventory.getStackQuantity(InventoryType.CutlassSweep), 1)
        self.assertEqual(inventory.getStackQuantity(InventoryType.UnspentCutlass), 1)

        avatar.spendSkillPoint(InventoryType.CutlassSweep)
        self.assertEqual(inventory.getStackQuantity(InventoryType.CutlassSweep), 2)
        self.assertEqual(inventory.getStackQuantity(InventoryType.UnspentCutlass), 0)
        inventory.sendUpdateToAvatarId.assert_any_call(
            avatar.doId, 'stack', [InventoryType.CutlassSweep, 2])
        avatar.sendUpdateToAvatarId.assert_called_once_with(
            avatar.doId, 'spentSkillPoint', [InventoryType.CutlassSweep])

        npc.swordTutorialPt1(avatar.doId)
        npc.levelUpCutlass(avatar.doId)
        trade.giveReputation.assert_called_once()
        self.assertEqual(inventory.getStackQuantity(InventoryType.CutlassSweep), 2)
        self.assertEqual(inventory.getStackQuantity(InventoryType.UnspentCutlass), 0)

    def test_sword_lesson_for_another_avatar_is_refused(self):
        avatar = self.makeAvatar(PiratesGlobals.TUT_GOT_CUTLASS - 1)
        npc = self.makeNpc(avatar, senderId=avatar.doId + 1)
        npc.swordTutorialPt1(avatar.doId)
        npc.air.tradeMgr.createTrade.assert_not_called()
        npc.air.logPotentialHacker.assert_called_once()

    def test_sword_lesson_does_not_reward_finished_tutorials(self):
        avatar = self.makeAvatar(PiratesGlobals.TUT_FINISHED)
        npc = self.makeNpc(avatar)
        npc.swordTutorialPt1(avatar.doId)
        npc.air.tradeMgr.createTrade.assert_not_called()

    def test_leveled_cutlass_is_left_alone(self):
        avatar = self.makeAvatar(PiratesGlobals.TUT_GOT_CUTLASS - 1,
                                 reputation=ReputationGlobals.getTotalReputation(InventoryType.CutlassRep, 2))
        npc = self.makeNpc(avatar)
        npc.levelUpCutlass(avatar.doId)
        npc.air.tradeMgr.createTrade.assert_not_called()

    def test_cutlass_level_up_for_another_avatar_is_refused(self):
        avatar = self.makeAvatar(PiratesGlobals.TUT_GOT_CUTLASS - 1)
        npc = self.makeNpc(avatar, senderId=avatar.doId + 1)
        npc.levelUpCutlass(avatar.doId)
        npc.air.tradeMgr.createTrade.assert_not_called()
        npc.air.logPotentialHacker.assert_called_once()

    def test_tutorial_ship_is_built_with_the_chosen_name(self):
        avatar = self.makeAvatar(PiratesGlobals.TUT_GOT_SHIP - 1)
        npc = self.makeNpc(avatar)
        npc.shipTutorialPt1(avatar.doId, ['Black Gull', []])
        args, kwargs = npc.air.shipLoader.createShip.call_args
        self.assertEqual(args, (avatar, ShipGlobals.INTERCEPTORL1, 'Black Gull'))

        # the quest's ShipReward hands over the constructed ship, Darby's
        # closing dialog has been waiting for it...
        heard = self.listenForShip()
        kwargs['callback'](5000)
        self.assertEqual(avatar.constructedShipDoId, 5000)
        self.assertEqual(heard, [True])

    def test_failed_tutorial_ship_asks_for_another_name(self):
        avatar = self.makeAvatar(PiratesGlobals.TUT_GOT_SHIP - 1)
        npc = self.makeNpc(avatar)
        npc.d_playDialogMovie = Mock()
        heard = self.listenForShip()
        npc.shipTutorialPt1(avatar.doId, ['Black Gull', []])
        npc.air.shipLoader.createShip.call_args[1]['callback'](0)
        self.assertEqual(heard, [])
        self.assertEqual(avatar.constructedShipDoId, 0)
        npc.d_playDialogMovie.assert_called_once_with(avatar.doId, 'quest_tut_darby_ship1')

        npc.shipTutorialPt1(avatar.doId, ['Black Gull', []])
        self.assertEqual(npc.air.shipLoader.createShip.call_count, 2)

    def test_ship_owner_moves_straight_on_to_the_closing_dialog(self):
        owner = self.makeAvatar(PiratesGlobals.TUT_GOT_SHIP - 1, ships=[5000])
        npc = self.makeNpc(owner)
        heard = self.listenForShip()
        npc.shipTutorialPt1(owner.doId, ['Black Gull', []])
        npc.air.shipLoader.createShip.assert_not_called()
        self.assertEqual(heard, [True])

    def test_tutorial_ship_is_only_built_once(self):
        avatar = self.makeAvatar(PiratesGlobals.TUT_GOT_SHIP - 1)
        npc = self.makeNpc(avatar)
        npc.shipTutorialPt1(avatar.doId, ['Black Gull', []])
        npc.shipTutorialPt1(avatar.doId, ['Black Gull', []])
        self.assertEqual(npc.air.shipLoader.createShip.call_count, 1)

        owner = self.makeAvatar(PiratesGlobals.TUT_GOT_SHIP - 1, ships=[5000])
        npc = self.makeNpc(owner)
        npc.shipTutorialPt1(owner.doId, ['Black Gull', []])
        npc.air.shipLoader.createShip.assert_not_called()

    def test_no_tutorial_ship_after_the_tutorial(self):
        avatar = self.makeAvatar(PiratesGlobals.TUT_GOT_SHIP)
        npc = self.makeNpc(avatar)
        npc.shipTutorialPt1(avatar.doId, ['Black Gull', []])
        npc.air.shipLoader.createShip.assert_not_called()


if __name__ == '__main__':
    unittest.main()
