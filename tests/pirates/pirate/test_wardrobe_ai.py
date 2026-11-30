import os
import unittest
from collections import defaultdict
from unittest.mock import Mock, patch

from panda3d.direct import DCFile, DCPacker

from tests import REPO_ROOT
from tests.pirates.pirate.test_player_pirate_ai import makePlayer
from tests.pirates.economy.test_accessories_shop_ai import storeClothing, storeJewelry, storeTattoos, SHOP_ID
from pirates.economy.AvatarAccessoriesManagerAI import AvatarAccessoriesManagerAI, packClothing
from pirates.economy.DistributedShopKeeperAI import DistributedShopKeeperAI
from pirates.makeapirate import ClothingGlobals, JewelryGlobals, TattooGlobals
from pirates.minigame.DistributedGameTableAI import DistributedGameTableAI
from pirates.pirate import AvatarTypes
from pirates.pirate.HumanDNAAI import HumanDNAAI
from pirates.pirate.PlayerPirateGameFSMAI import PlayerPirateGameFSMAI


class WardrobeTests(unittest.TestCase):
    def setUp(self):
        self.player = makePlayer()
        HumanDNAAI.__init__(self.player, 'm')
        self.player.DISLid = 123
        self.player.air.doId2do = {self.player.doId: self.player}
        self.player.air.dclassesByName = defaultdict(Mock)
        self.player.air.getAvatarExitEvent = Mock(return_value='avatar-exit')
        self.player.air.writeServerEvent = Mock()
        self.player.air.systemMessage = Mock()
        self.manager = AvatarAccessoriesManagerAI.__new__(AvatarAccessoriesManagerAI)
        self.manager.air = self.player.air
        self.manager.context = 0
        self.manager.callbacks = {}
        self.manager.clothing = {}
        self.manager.jewelry = {}
        self.manager.tattoos = {}
        self.manager.acceptOnce = Mock()
        self.manager.sendUpdate = Mock()
        self.player.air.accessoriesManager = self.manager
        self.hat, self.color = storeClothing(ClothingGlobals.HAT)[0]
        self.shirt, self.shirtColor = storeClothing(ClothingGlobals.SHIRT)[0]
        self.earring = storeJewelry(JewelryGlobals.LEAR)[0]

    def respondClothing(self, items):
        context = self.manager.sendUpdate.call_args[0][1][0]
        self.manager.responseClothingFromDB(context, [packClothing(*item) for item in items])

    def respondJewelry(self, items):
        context = self.manager.sendUpdate.call_args[0][1][0]
        self.manager.responseJewelryList(context, items)

    def respondTattoos(self, items):
        context = self.manager.sendUpdate.call_args.args[1][0]
        self.manager.responseTattooList(context, items)

    def test_tattoo_list_and_equip_protocol_round_trip(self):
        uid, = storeTattoos(SHOP_ID, TattooGlobals.ZONE2)
        self.player.requestWardrobeTattoos()
        self.respondTattoos([uid])
        self.player.sendUpdateToAvatarId.assert_called_once_with(
            self.player.doId, 'responseWardrobeTattoos', [[uid]])
        dc = DCFile()
        root = os.path.join(str(REPO_ROOT), 'astron', 'dclass')
        self.assertTrue(dc.read(os.path.join(root, 'otp.dc')))
        self.assertTrue(dc.read(os.path.join(root, 'pirates.dc')))
        dclass = dc.getClassByName('DistributedPlayerPirate')
        for fieldName, values in [
                ('requestWardrobeTattoos', []),
                ('responseWardrobeTattoos', [[uid]]),
                ('responseWardrobeTattoos', [[]]),
                ('requestWardrobeTattoo', [TattooGlobals.ZONE2, uid]),
                ('requestWardrobeTattoo', [TattooGlobals.ZONE2, -1])]:
            field = dclass.getFieldByName(fieldName)
            if fieldName == 'responseWardrobeTattoos':
                self.assertTrue(field.isOwnrecv())
            else:
                self.assertTrue(field.isOwnsend())
                self.assertTrue(field.isAirecv())
            self.assertFalse(field.isBroadcast())
            packer = DCPacker()
            packer.beginPack(field)
            field.packArgs(packer, values)
            self.assertTrue(packer.endPack(), fieldName)
            unpacker = DCPacker()
            unpacker.setUnpackData(packer.getBytes())
            unpacker.beginUnpack(field)
            self.assertEqual(list(field.unpackArgs(unpacker)), values)
            self.assertTrue(unpacker.endUnpack())

    def test_owned_tattoos_equip_and_remove_each_slot_for_both_genders(self):
        for gender in ('m', 'f'):
            self.player.setGender(gender)
            for zone, fieldName in TattooGlobals.TattooZoneFields.items():
                uid, = storeTattoos(SHOP_ID, zone)
                self.player.requestWardrobeTattoo(zone, uid)
                self.respondTattoos([uid])
                self.assertEqual(list(getattr(self.player, 'get' + fieldName)()),
                    TattooGlobals.getTattooDNA(gender, uid))
                fields = [call.args[0] for call in self.player.sendUpdate.call_args_list]
                self.assertIn('set' + fieldName, fields)
                self.assertIn('setTattoos', fields)
                self.player.requestWardrobeTattoo(zone, -1)
                self.respondTattoos([uid])
                self.assertEqual(list(getattr(self.player, 'get' + fieldName)()),
                    TattooGlobals.getTattooDNA(gender, -1))
                self.assertEqual(self.manager.tattoos[self.player.doId], [uid])
        self.player.air.systemMessage.assert_not_called()

    def test_tattoo_rejects_other_sender_wrong_slot_and_unowned_item(self):
        uid, = storeTattoos(SHOP_ID, TattooGlobals.ZONE2)
        self.player.air.getAvatarIdFromSender.return_value += 1
        self.player.requestWardrobeTattoos()
        self.player.requestWardrobeTattoo(TattooGlobals.ZONE2, uid)
        self.manager.sendUpdate.assert_not_called()
        self.player.air.getAvatarIdFromSender.return_value = self.player.doId
        self.player.requestWardrobeTattoo(TattooGlobals.ZONE3, uid)
        self.player.requestWardrobeTattoo(255, -1)
        self.manager.sendUpdate.assert_not_called()
        self.player.requestWardrobeTattoo(TattooGlobals.ZONE2, uid)
        self.respondTattoos([])
        self.player.sendUpdate.assert_not_called()
        self.assertEqual(self.player.air.systemMessage.call_count, 3)
        self.player.air.writeServerEvent.assert_called_once()

    def test_pending_failed_tattoo_purchase_does_not_authorize_wardrobe_equip(self):
        uid, = storeTattoos(SHOP_ID, TattooGlobals.ZONE2)
        self.manager.addTattoo(self.player.doId, uid)
        context = self.manager.sendUpdate.call_args.args[1][0]
        self.player.requestWardrobeTattoo(TattooGlobals.ZONE2, uid)
        self.assertEqual(self.manager.sendUpdate.call_count, 1)
        self.manager.responseTattooAddDB(context, 0, self.player.doId, uid)
        self.assertEqual(self.manager.sendUpdate.call_args.args[0], 'requestTattooListDB')
        self.respondTattoos([])
        self.player.sendUpdate.assert_not_called()
        self.player.air.writeServerEvent.assert_called_once()

    def test_newer_tattoo_removal_wins_over_delayed_equip(self):
        uid, = storeTattoos(SHOP_ID, TattooGlobals.ZONE2)
        self.player.requestWardrobeTattoo(TattooGlobals.ZONE2, uid)
        first = self.manager.sendUpdate.call_args.args[1][0]
        self.player.requestWardrobeTattoo(TattooGlobals.ZONE2, -1)
        self.respondTattoos([uid])
        self.manager.responseTattooList(first, [uid])
        self.assertEqual(self.player.getTattooZone2()[0], 0)
        self.assertEqual(sum(call.args[0] == 'setTattoos'
            for call in self.player.sendUpdate.call_args_list), 1)

    def test_tattoo_load_rechecks_state_and_disconnect(self):
        uid, = storeTattoos(SHOP_ID, TattooGlobals.ZONE2)
        self.player.gameFSM.getCurrentOrNextState.return_value = 'NPCInteract'
        self.player.requestWardrobeTattoo(TattooGlobals.ZONE2, uid)
        self.manager.sendUpdate.assert_not_called()
        self.player.gameFSM.getCurrentOrNextState.return_value = 'LandRoam'
        self.player.requestWardrobeTattoo(TattooGlobals.ZONE2, uid)
        self.player.gameFSM.getCurrentOrNextState.return_value = 'Death'
        self.respondTattoos([uid])
        self.player.sendUpdate.assert_not_called()
        self.assertEqual(self.player.air.systemMessage.call_count, 2)
        self.player.gameFSM.getCurrentOrNextState.return_value = 'LandRoam'
        self.player.requestWardrobeTattoo(TattooGlobals.ZONE2, uid)
        self.player.air.doId2do.pop(self.player.doId)
        self.respondTattoos([uid])
        self.player.sendUpdate.assert_not_called()

    def test_lists_and_protocol_pack(self):
        self.player.requestWardrobe()
        self.respondClothing([(self.hat, self.color, 0)])
        self.respondJewelry([self.earring])
        args = self.player.sendUpdateToAvatarId.call_args[0][2]
        self.assertEqual(args, [[[self.hat, self.color, 0]], [self.earring]])
        dc = DCFile()
        root = os.path.join(str(REPO_ROOT), 'astron', 'dclass')
        self.assertTrue(dc.read(os.path.join(root, 'otp.dc')))
        self.assertTrue(dc.read(os.path.join(root, 'pirates.dc')))
        dclass = dc.getClassByName('DistributedPlayerPirate')
        for fieldName, values in [('requestWardrobe', []), ('responseWardrobe', args),
                                  ('requestWardrobeClothing', [self.hat, self.color, ClothingGlobals.HAT]),
                                  ('requestWardrobeJewelry', [JewelryGlobals.LEAR, self.earring])]:
            field = dclass.getFieldByName(fieldName)
            if fieldName != 'responseWardrobe':
                self.assertTrue(field.isOwnsend())
                self.assertTrue(field.isAirecv())
                self.assertFalse(field.isBroadcast())
            else:
                self.assertTrue(field.isOwnrecv())
            packer = DCPacker()
            packer.beginPack(field)
            field.packArgs(packer, values)
            self.assertTrue(packer.endPack(), fieldName)

    def test_newer_wardrobe_list_wins_when_jewelry_response_is_delayed(self):
        self.player.requestWardrobe()
        self.respondClothing([(self.hat, self.color, 0)])
        oldJewelryContext = self.manager.sendUpdate.call_args.args[1][0]
        self.manager.beginWardrobeChange(self.player.doId, 'clothing')
        self.manager.finishWardrobeChange(self.player.doId, 'clothing')
        self.player.requestWardrobe()
        self.respondClothing([(self.shirt, self.shirtColor, 0)])
        self.respondJewelry([self.earring])
        self.manager.responseJewelryList(oldJewelryContext, [self.earring])

        self.player.sendUpdateToAvatarId.assert_called_once_with(
            self.player.doId, 'responseWardrobe',
            [[[self.shirt, self.shirtColor, 0]], [self.earring]])

    def test_newer_tattoo_list_wins_when_response_is_delayed(self):
        callbacks = []
        self.manager.getTattoos = lambda avatarId, callback: callbacks.append(callback)
        uid, = storeTattoos(SHOP_ID, TattooGlobals.ZONE2)

        self.player.requestWardrobeTattoos()
        self.player.requestWardrobeTattoos()
        callbacks[1]([uid])
        callbacks[0]([])

        self.player.sendUpdateToAvatarId.assert_called_once_with(
            self.player.doId, 'responseWardrobeTattoos', [[uid]])

    def test_wardrobe_refreshes_clothing_changed_during_jewelry_load(self):
        self.player.requestWardrobe()
        self.respondClothing([(self.hat, self.color, 0)])
        self.manager.beginWardrobeChange(self.player.doId, 'clothing')
        self.respondJewelry([self.earring])
        self.player.sendUpdateToAvatarId.assert_not_called()
        self.assertEqual(self.manager.sendUpdate.call_args.args[0], 'requestJewelryListDB')
        self.manager.finishWardrobeChange(self.player.doId, 'clothing')
        self.assertEqual(self.manager.sendUpdate.call_args.args[0], 'requestClothingFromDB')
        self.respondClothing([(self.shirt, self.shirtColor, 0)])
        self.respondJewelry([self.earring])
        self.player.sendUpdateToAvatarId.assert_called_once_with(
            self.player.doId, 'responseWardrobe',
            [[[self.shirt, self.shirtColor, 0]], [self.earring]])

    def test_stale_clothing_load_does_not_start_jewelry_load(self):
        callbacks = []
        self.manager.getClothing = lambda avatarId, callback: callbacks.append(callback)
        self.manager.getJewelry = Mock()
        self.player.requestWardrobe()
        self.player.requestWardrobe()

        callbacks[0]([[self.hat, self.color, 0]])
        self.manager.getJewelry.assert_not_called()
        callbacks[1]([[self.shirt, self.shirtColor, 0]])
        self.manager.getJewelry.assert_called_once()

    def test_list_categories_and_other_senders_do_not_cancel_each_other(self):
        clothes, jewelry, tattoos = [], [], []
        self.manager.getClothing = lambda avatarId, callback: clothes.append(callback)
        self.manager.getJewelry = lambda avatarId, callback: jewelry.append(callback)
        self.manager.getTattoos = lambda avatarId, callback: tattoos.append(callback)
        self.player.requestWardrobe()
        self.player.requestWardrobeTattoos()
        self.player.air.getAvatarIdFromSender.return_value += 1
        self.player.requestWardrobe()
        self.player.requestWardrobeTattoos()
        clothes[0]([[self.hat, self.color, 0]])
        tattoos[0]([])
        jewelry[0]([self.earring])
        self.assertEqual(self.player.sendUpdateToAvatarId.call_count, 2)

    def test_owned_clothing_and_jewelry_are_persisted_and_unequipped(self):
        self.player.requestWardrobeClothing(self.hat, self.color, ClothingGlobals.HAT)
        self.respondClothing([(self.hat, self.color, 0)])
        self.assertEqual(self.player.getHatIdx(), ClothingGlobals.UNIQUE_ID[self.hat][1])
        fields = [call.args[0] for call in self.player.sendUpdate.call_args_list]
        self.assertIn('setHatIdx', fields)
        self.assertIn('setClothes', fields)
        self.player.requestWardrobeClothing(0, 0, ClothingGlobals.HAT)
        self.respondClothing([(self.hat, self.color, 0)])
        self.assertEqual(self.player.getHatIdx(), 0)

        self.player.requestWardrobeJewelry(JewelryGlobals.LEAR, self.earring)
        self.respondJewelry([self.earring])
        item = JewelryGlobals.jewelry_id[self.earring]
        self.assertEqual(tuple(self.player.getJewelryZone1()), (item[0], item[4], item[5]))
        fields = [call.args[0] for call in self.player.sendUpdate.call_args_list]
        self.assertIn('setJewelryZone1', fields)
        self.assertIn('setJewelry', fields)
        self.player.requestWardrobeJewelry(JewelryGlobals.LEAR, -1)
        self.respondJewelry([self.earring])
        self.assertEqual(tuple(self.player.getJewelryZone1()), (0, 0, 0))
        self.player.air.systemMessage.assert_not_called()

    def test_invalid_sender_slot_gender_and_unowned_items(self):
        self.player.air.getAvatarIdFromSender.return_value += 1
        self.player.requestWardrobe()
        self.player.requestWardrobeClothing(self.hat, self.color, ClothingGlobals.HAT)
        self.player.requestWardrobeJewelry(JewelryGlobals.LEAR, self.earring)
        self.assertFalse(self.manager.sendUpdate.called)
        self.player.air.systemMessage.assert_not_called()
        self.player.air.getAvatarIdFromSender.return_value = self.player.doId
        self.player.requestWardrobeClothing(self.hat, self.color, ClothingGlobals.SHIRT)
        self.player.requestWardrobeClothing(0, 0, ClothingGlobals.PANT)
        femaleHat, color = storeClothing(ClothingGlobals.HAT, 'f')[0]
        self.player.requestWardrobeClothing(femaleHat, color, ClothingGlobals.HAT)
        self.player.requestWardrobeJewelry(JewelryGlobals.REAR, self.earring)
        self.assertFalse(self.manager.sendUpdate.called)
        self.player.requestWardrobeClothing(self.hat, self.color, ClothingGlobals.HAT)
        self.respondClothing([(self.hat, self.color + 1, 0)])
        self.player.requestWardrobeJewelry(JewelryGlobals.LEAR, self.earring)
        self.respondJewelry([])
        self.assertFalse(self.player.sendUpdate.called)
        self.assertEqual(self.player.air.logPotentialHacker.call_count, 7)
        self.assertEqual(self.player.air.writeServerEvent.call_count, 2)
        self.assertEqual(self.player.air.systemMessage.call_count, 6)

    def test_female_shirt_cannot_be_removed(self):
        self.player.setGender('f')
        self.player.requestWardrobeClothing(0, 0, ClothingGlobals.SHIRT)
        self.manager.sendUpdate.assert_not_called()
        self.player.air.logPotentialHacker.assert_called_once()

    def test_sea_chest_disabled_states_reject_changes_even_after_load(self):
        self.player.gameFSM.getCurrentOrNextState.return_value = 'NPCInteract'
        self.player.requestWardrobeClothing(self.hat, self.color, ClothingGlobals.HAT)
        self.player.requestWardrobeJewelry(JewelryGlobals.LEAR, self.earring)
        self.manager.sendUpdate.assert_not_called()
        self.assertEqual(self.player.air.systemMessage.call_count, 2)
        for call in self.player.air.systemMessage.call_args_list:
            self.assertIn('cannot change your wardrobe', call.args[0])
            self.assertEqual(call.args[1], self.player.GetPuppetConnectionChannel(self.player.doId))
        self.player.air.systemMessage.reset_mock()
        self.player.gameFSM.getCurrentOrNextState.return_value = 'Battle'
        self.player.requestWardrobeClothing(self.hat, self.color, ClothingGlobals.HAT)
        self.player.gameFSM.getCurrentOrNextState.return_value = 'Death'
        self.respondClothing([(self.hat, self.color, 0)])
        self.player.sendUpdate.assert_not_called()
        self.player.air.systemMessage.assert_called_once()
        self.assertIn('cannot change your wardrobe', self.player.air.systemMessage.call_args.args[0])

    def test_parlor_game_blocks_wardrobe_changes(self):
        uid, = storeTattoos(SHOP_ID, TattooGlobals.ZONE2)
        self.player.gameFSM = PlayerPirateGameFSMAI(self.player.air, self.player)
        self.player.gameFSM.request('ParlorGame')
        self.player.requestWardrobeClothing(self.hat, self.color, ClothingGlobals.HAT)
        self.player.requestWardrobeJewelry(JewelryGlobals.LEAR, self.earring)
        self.player.requestWardrobeTattoo(TattooGlobals.ZONE2, uid)

        self.manager.sendUpdate.assert_not_called()
        self.assertEqual(self.player.air.systemMessage.call_count, 3)
        self.player.gameFSM.destroy()

    def test_entering_parlor_game_during_wardrobe_load_blocks_changes(self):
        uid, = storeTattoos(SHOP_ID, TattooGlobals.ZONE2)
        requests = [
            (lambda: self.player.requestWardrobeClothing(self.hat, self.color, ClothingGlobals.HAT),
             lambda: self.respondClothing([(self.hat, self.color, 0)])),
            (lambda: self.player.requestWardrobeJewelry(JewelryGlobals.LEAR, self.earring),
             lambda: self.respondJewelry([self.earring])),
            (lambda: self.player.requestWardrobeTattoo(TattooGlobals.ZONE2, uid),
             lambda: self.respondTattoos([uid])),
        ]
        for request, respond in requests:
            self.player.gameFSM.getCurrentOrNextState.return_value = 'LandRoam'
            request()
            self.player.gameFSM.getCurrentOrNextState.return_value = 'ParlorGame'
            respond()
        self.assertEqual(self.player.air.systemMessage.call_count, 3)
        self.player.sendUpdate.assert_not_called()

    def test_server_seat_blocks_wardrobe_before_client_state_and_after_load(self):
        table = DistributedGameTableAI(self.player.air)
        table.doId = 5000
        table.sendUpdate = Mock()
        table.acceptOnce = Mock()
        table.ignore = Mock()
        uid, = storeTattoos(SHOP_ID, TattooGlobals.ZONE2)
        requests = [
            (lambda: self.player.requestWardrobeClothing(self.hat, self.color, ClothingGlobals.HAT),
             lambda: self.respondClothing([(self.hat, self.color, 0)])),
            (lambda: self.player.requestWardrobeJewelry(JewelryGlobals.LEAR, self.earring),
             lambda: self.respondJewelry([self.earring])),
            (lambda: self.player.requestWardrobeTattoo(TattooGlobals.ZONE2, uid),
             lambda: self.respondTattoos([uid])),
        ]
        for request, respond in requests:
            request()
            table.avatarSit(self.player, 0)
            respond()
            request()
            table.avatarStand(self.player, 0)

        self.assertEqual(self.player.air.systemMessage.call_count, 6)
        self.assertEqual(self.manager.sendUpdate.call_count, 3)
        self.player.sendUpdate.assert_not_called()
        self.player.requestWardrobeClothing(self.hat, self.color, ClothingGlobals.HAT)
        self.respondClothing([(self.hat, self.color, 0)])
        self.assertEqual(self.player.getHatIdx(), ClothingGlobals.UNIQUE_ID[self.hat][1])

    def test_server_seat_tracking_survives_other_table_exit_and_cleans_up(self):
        tables = [DistributedGameTableAI(self.player.air) for _ in range(2)]
        for index, table in enumerate(tables):
            table.doId = 5000 + index
            table.sendUpdate = Mock()
            table.acceptOnce = Mock()
            table.ignore = Mock()
            table.avatarSit(self.player, 0)
        tables[0]._avatarUnexpectedExit(self.player)
        self.player.requestWardrobeClothing(self.hat, self.color, ClothingGlobals.HAT)
        self.manager.sendUpdate.assert_not_called()
        with patch('pirates.minigame.DistributedGameTableAI.DistributedInteractiveAI.delete'):
            tables[1].delete()
        self.player.requestWardrobeClothing(self.hat, self.color, ClothingGlobals.HAT)
        self.respondClothing([(self.hat, self.color, 0)])
        self.assertEqual(self.player.getHatIdx(), ClothingGlobals.UNIQUE_ID[self.hat][1])

    def test_removal_and_jewelry_report_state_change_during_load(self):
        requests = [
            (lambda: self.player.requestWardrobeClothing(0, 0, ClothingGlobals.HAT),
             lambda: self.respondClothing([(self.hat, self.color, 0)])),
            (lambda: self.player.requestWardrobeJewelry(JewelryGlobals.LEAR, -1),
             lambda: self.respondJewelry([self.earring])),
        ]
        for request, respond in requests:
            self.player.gameFSM.getCurrentOrNextState.return_value = 'LandRoam'
            request()
            self.player.gameFSM.getCurrentOrNextState.return_value = 'NPCInteract'
            respond()
        self.assertEqual(self.player.air.systemMessage.call_count, 2)
        self.player.sendUpdate.assert_not_called()

    def test_rejected_newer_request_cancels_pending_same_slot_request(self):
        self.player.requestWardrobeClothing(self.hat, self.color, ClothingGlobals.HAT)
        clothingContext = self.manager.sendUpdate.call_args.args[1][0]
        self.player.requestWardrobeJewelry(JewelryGlobals.LEAR, self.earring)
        jewelryContext = self.manager.sendUpdate.call_args.args[1][0]
        self.player.gameFSM.getCurrentOrNextState.return_value = 'NPCInteract'
        self.player.requestWardrobeClothing(0, 0, ClothingGlobals.HAT)
        self.player.requestWardrobeJewelry(JewelryGlobals.LEAR, -1)
        self.player.gameFSM.getCurrentOrNextState.return_value = 'LandRoam'
        self.manager.responseClothingFromDB(clothingContext, [packClothing(self.hat, self.color)])
        self.manager.responseJewelryList(jewelryContext, [self.earring])
        self.player.sendUpdate.assert_not_called()
        self.assertEqual(self.player.air.systemMessage.call_count, 2)

    def test_stale_clothing_and_jewelry_report_failure_to_owner(self):
        self.player.requestWardrobeClothing(self.hat, self.color, ClothingGlobals.HAT)
        self.respondClothing([(self.shirt, self.shirtColor, 1)])
        self.player.requestWardrobeJewelry(JewelryGlobals.LEAR, self.earring)
        self.respondJewelry([])
        self.assertEqual(self.player.air.systemMessage.call_count, 2)
        for call in self.player.air.systemMessage.call_args_list:
            self.assertIn('no longer in your wardrobe', call.args[0])
            self.assertEqual(call.args[1], self.player.GetPuppetConnectionChannel(self.player.doId))
        for call in self.player.air.writeServerEvent.call_args_list:
            self.assertEqual(call.args[0], 'wardrobe-equip-rejected')
        self.player.sendUpdate.assert_not_called()

    def test_stale_database_response_after_sale_is_reloaded(self):
        self.player.requestWardrobeClothing(self.hat, self.color, ClothingGlobals.HAT)
        oldContext = self.manager.sendUpdate.call_args[0][1][0]
        self.manager.removeClothing(self.player.doId, [(self.hat, self.color)])
        removeContext = self.manager.sendUpdate.call_args[0][1][0]
        self.manager.responseClothingDeleteDB(removeContext, 1, self.player.doId)
        self.manager.responseClothingFromDB(oldContext, [packClothing(self.hat, self.color)])
        self.assertEqual(self.manager.sendUpdate.call_args[0][0], 'requestClothingFromDB')
        self.respondClothing([(storeClothing(ClothingGlobals.SHIRT)[0][0], 0, 1)])
        self.player.sendUpdate.assert_not_called()
        self.player.air.writeServerEvent.assert_called_once()

    def test_pending_failed_jewelry_purchase_is_not_ownership(self):
        self.manager.addJewelry(self.player.doId, self.earring)
        purchaseContext = self.manager.sendUpdate.call_args[0][1][0]
        self.player.requestWardrobeJewelry(JewelryGlobals.LEAR, self.earring)
        self.assertEqual(self.manager.sendUpdate.call_count, 1)
        self.manager.responseJewelryAddDB(purchaseContext, 0, self.player.doId, self.earring)
        self.assertEqual(self.manager.sendUpdate.call_args[0][0], 'requestJewelryListDB')
        self.respondJewelry([])
        self.player.sendUpdate.assert_not_called()
        self.player.air.writeServerEvent.assert_called_once()

    def test_reads_wait_for_pending_clothing_sale_before_using_cache(self):
        self.manager.clothing[self.player.doId] = [[self.hat, self.color, 0]]
        self.manager.removeClothing(self.player.doId, [(self.hat, self.color)])
        removeContext = self.manager.sendUpdate.call_args[0][1][0]
        self.manager.getClothing(self.player.doId, lambda items: None)
        cached = []
        self.manager.getClothing(self.player.doId, cached.append, useCache=True)
        self.assertEqual(self.manager.sendUpdate.call_count, 1)
        self.assertEqual(cached, [])
        self.manager.responseClothingDeleteDB(removeContext, 1, self.player.doId)
        self.assertEqual(self.manager.sendUpdate.call_count, 3)
        contexts = [call.args[1][0] for call in self.manager.sendUpdate.call_args_list[1:]]
        for context in contexts:
            self.manager.responseClothingFromDB(context, [packClothing(self.shirt, self.shirtColor, 1)])
        self.assertNotIn([self.hat, self.color, 0], cached[0])

    def test_reads_wait_for_pending_jewelry_sale_before_using_cache(self):
        self.manager.jewelry[self.player.doId] = [self.earring]
        self.manager.removeJewelry(self.player.doId, self.earring)
        removeContext = self.manager.sendUpdate.call_args[0][1][0]
        cached = []
        self.manager.getJewelry(self.player.doId, cached.append, useCache=True)
        self.assertEqual(cached, [])
        self.manager.responseJewelryDeleteDB(removeContext, 1, self.player.doId, self.earring)
        self.assertEqual(self.manager.sendUpdate.call_args[0][0], 'requestJewelryListDB')
        self.respondJewelry([])
        self.assertEqual(cached, [[]])

    def test_reads_wait_for_all_writes_and_reload_after_failed_sale(self):
        self.manager.jewelry[self.player.doId] = [self.earring]
        self.manager.removeJewelry(self.player.doId, self.earring)
        removeContext = self.manager.sendUpdate.call_args[0][1][0]
        self.manager.addJewelry(self.player.doId, self.earring)
        addContext = self.manager.sendUpdate.call_args[0][1][0]
        cached = []
        self.manager.getJewelry(self.player.doId, cached.append, useCache=True)
        self.manager.responseJewelryDeleteDB(removeContext, 0, self.player.doId, self.earring)
        self.assertEqual(self.manager.sendUpdate.call_count, 2)
        self.manager.responseJewelryAddDB(addContext, 1, self.player.doId, self.earring)
        self.assertEqual(self.manager.sendUpdate.call_args[0][0], 'requestJewelryListDB')
        self.respondJewelry([self.earring])
        self.assertEqual(cached, [[self.earring]])

    def test_old_read_cannot_repopulate_cache_during_pending_sale(self):
        self.manager.clothing[self.player.doId] = [[self.hat, self.color, 0]]
        first = []
        self.manager.getClothing(self.player.doId, first.append)
        readContext = self.manager.sendUpdate.call_args[0][1][0]
        self.manager.removeClothing(self.player.doId, [(self.hat, self.color)])
        removeContext = self.manager.sendUpdate.call_args[0][1][0]
        self.manager.responseClothingFromDB(readContext, [packClothing(self.hat, self.color)])
        cached = []
        self.manager.getClothing(self.player.doId, cached.append, useCache=True)
        self.player.requestWardrobeClothing(self.hat, self.color, ClothingGlobals.HAT)
        self.assertEqual(first, [])
        self.assertEqual(cached, [])
        self.assertNotIn([self.hat, self.color, 0], self.manager.clothing[self.player.doId])
        self.assertEqual(self.manager.sendUpdate.call_count, 2)
        self.manager.responseClothingDeleteDB(removeContext, 1, self.player.doId)
        contexts = [call.args[1][0] for call in self.manager.sendUpdate.call_args_list[2:]]
        self.assertEqual(len(contexts), 3)
        for context in contexts:
            self.manager.responseClothingFromDB(context, [packClothing(self.shirt, self.shirtColor, 1)])
        self.assertNotIn([self.hat, self.color, 0], first[0])
        self.assertNotIn([self.hat, self.color, 0], cached[0])
        self.player.sendUpdate.assert_not_called()

    def test_shop_equip_cannot_use_cache_during_pending_sale(self):
        shop = DistributedShopKeeperAI.__new__(DistributedShopKeeperAI)
        shop.air = self.player.air
        shop.avatarType = AvatarTypes.Tailor
        shop.sendUpdateToAvatarId = Mock()
        self.manager.clothing[self.player.doId] = [[self.hat, self.color, 0]]
        self.manager.getClothing(self.player.doId, lambda items: None)
        readContext = self.manager.sendUpdate.call_args[0][1][0]
        self.manager.removeClothing(self.player.doId, [(self.hat, self.color)])
        removeContext = self.manager.sendUpdate.call_args[0][1][0]
        self.manager.responseClothingFromDB(readContext, [packClothing(self.hat, self.color)])
        shop.requestAccessoryEquip([[self.hat, self.color, ClothingGlobals.HAT]])
        self.assertEqual(self.manager.sendUpdate.call_count, 2)
        self.player.sendUpdate.assert_not_called()
        self.manager.responseClothingDeleteDB(removeContext, 1, self.player.doId)
        contexts = [call.args[1][0] for call in self.manager.sendUpdate.call_args_list[2:]]
        self.assertEqual(len(contexts), 2)
        for context in contexts:
            self.manager.responseClothingFromDB(context, [packClothing(self.shirt, self.shirtColor, 1)])
        self.player.sendUpdate.assert_not_called()
        shop.sendUpdateToAvatarId.assert_called()

    def test_disconnected_or_superseded_request_does_not_apply(self):
        self.player.requestWardrobeClothing(self.hat, self.color, ClothingGlobals.HAT)
        oldContext = self.manager.sendUpdate.call_args[0][1][0]
        self.player.requestWardrobeClothing(0, 0, ClothingGlobals.HAT)
        self.respondClothing([(self.hat, self.color, 0)])
        self.player.sendUpdate.reset_mock()
        self.manager.responseClothingFromDB(oldContext, [packClothing(self.hat, self.color)])
        self.player.sendUpdate.assert_not_called()
        self.player.air.systemMessage.assert_not_called()
        self.player.requestWardrobeJewelry(JewelryGlobals.LEAR, self.earring)
        self.player.air.doId2do.pop(self.player.doId)
        self.respondJewelry([self.earring])
        self.player.sendUpdate.assert_not_called()
        self.player.air.systemMessage.assert_not_called()


if __name__ == '__main__':
    unittest.main()
