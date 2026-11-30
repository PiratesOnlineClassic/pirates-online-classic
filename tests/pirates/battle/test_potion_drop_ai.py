import builtins
import unittest
from types import SimpleNamespace
from unittest.mock import Mock, call, patch

from tests.pirates.pirate.test_player_pirate_ai import makePlayer
from tests.pirates.uberdog.test_inventory_persistence_ai import makeInventory

from pirates.battle import EnemyGlobals, LootGlobals, WeaponGlobals
from pirates.battle.BattleManagerAI import BattleManagerAI
from pirates.pirate import AvatarTypes
from pirates.pirate.BattleNPCGameFSMAI import BattleNPCGameFSMAI
from pirates.piratesbase import Freebooter, PLocalizer
from pirates.uberdog.UberDogGlobals import InventoryType


class PotionSelectionTests(unittest.TestCase):

    def test_weighted_selection_and_boundaries(self):
        cases = (
            (0.0, InventoryType.Potion1),
            (0.499999, InventoryType.Potion1),
            (0.5, InventoryType.Potion2),
            (0.749999, InventoryType.Potion2),
            (0.75, InventoryType.Potion3),
            (0.899999, InventoryType.Potion3),
            (0.9, InventoryType.Potion4),
            (0.979999, InventoryType.Potion4),
            (0.98, InventoryType.Potion5),
            (0.999999, InventoryType.Potion5),
        )
        for roll, expected in cases:
            with self.subTest(roll=roll), patch.object(LootGlobals.random, 'random', return_value=roll):
                self.assertEqual(LootGlobals.getPotionDrop(), expected)


class PotionRewardTests(unittest.TestCase):

    def setUp(self):
        taskMgr = patch.object(builtins, 'taskMgr', Mock())
        taskMgr.start()
        self.addCleanup(taskMgr.stop)

        self.player = makePlayer(doId=42, hp=20)
        self.inventory = makeInventory()
        self.inventory.ownerId = self.player.doId
        self.player.inventory = self.inventory
        self.player.battleSkillDiary = Mock()
        self.player.battleSkillDiary.getSkills.return_value = []
        self.target = SimpleNamespace(
            doId=1000,
            getAvatarType=lambda: AvatarTypes.Navy,
            getLevel=lambda: 10,
            getSpawnNode=lambda: None,
            b_setCurrentTarget=Mock(),
        )
        self.air = SimpleNamespace(
            doId2do={self.player.doId: self.player},
            targetMgr=SimpleNamespace(
                getAttackers=Mock(return_value=[self.player.doId]),
                clearTarget=Mock(),
            ),
            questMgr=Mock(),
            newsManager=Mock(isHolidayActive=Mock(return_value=False)),
            getAvatarIdFromSender=Mock(return_value=self.player.doId),
            logPotentialHacker=Mock(),
            systemMessage=Mock(),
        )
        self.inventory.air = self.air
        self.player.air = self.air
        self.manager = BattleManagerAI.__new__(BattleManagerAI)
        self.manager.air = self.air
        self.manager.getModifiedRechargeTime = Mock(return_value=50)
        self.air.battleMgr = self.manager

    def reward(self, rolls):
        with patch.object(EnemyGlobals, 'getGoldDrop', return_value=9), \
                patch.object(LootGlobals.random, 'random', side_effect=rolls):
            self.manager.rewardAttacker(self.player, self.target)

    def test_death_rewards_persist_and_potion_can_be_used(self):
        cardId = InventoryType.begin_Cards + 2
        collectionId = InventoryType.Collection_Set3_Part2
        potionId = InventoryType.Potion3
        fsm = BattleNPCGameFSMAI.__new__(BattleNPCGameFSMAI)
        fsm.air = self.air
        fsm.avatar = self.target

        with patch.object(EnemyGlobals, 'getGoldDrop', return_value=9), \
                patch.object(LootGlobals, 'getCollectionDrop', return_value=collectionId), \
                patch.object(LootGlobals.random, 'randint', return_value=cardId), \
                patch.object(LootGlobals.random, 'random', side_effect=[0.0, 0.0, 0.0, 0.76]):
            fsm.enterDeath()

        self.assertEqual(self.inventory.getGoldInPocket(), 9)
        self.assertEqual(self.inventory.getStackQuantity(cardId), 1)
        self.assertEqual(self.inventory.getStackQuantity(collectionId), 1)
        self.assertEqual(self.inventory.getTonics()[potionId], 1)
        self.player.sendUpdate.assert_has_calls([
            call('sendCardMessage', [cardId]),
            call('sendLootMessage', [collectionId]),
        ], any_order=True)
        self.assertNotIn(call('sendLootMessage', [potionId]), self.player.sendUpdate.call_args_list)
        self.air.systemMessage.assert_called_once_with(
            PLocalizer.PotionLootMessage % PLocalizer.InventoryTypeNames[potionId],
            self.player.GetPuppetConnectionChannel(self.player.doId))
        self.inventory.sendUpdateToAvatarId.assert_any_call(
            self.player.doId, 'stack', [potionId, 1])
        self.air.questMgr.enemyDefeated.assert_called_once_with(self.player, self.target)
        self.air.targetMgr.clearTarget.assert_called_once_with(self.target)

        self.inventory.flushPersistedFields()
        stored = dict(self.inventory.sendUpdate.call_args.args[1][0])
        self.assertEqual(stored[potionId], 1)

        try:
            heal = WeaponGlobals.getAttackSelfHP(potionId)
        except (AttributeError, KeyError, NameError):
            self.skipTest('real WeaponGlobals data is required; run this module separately')
        if not isinstance(heal, (int, float)):
            self.skipTest('real WeaponGlobals data is required; run this module separately')
        self.assertGreater(heal, 0)
        result = self.manager.getTargetedSkillResult(
            self.player, None, InventoryType.UseItem, potionId, [], 0, (0, 0, 0))
        self.assertEqual(result[:2], [InventoryType.UseItem, potionId])
        self.assertEqual(self.player.getHp()[0], min(20 + heal, self.player.getAdjMaxHp()))
        self.assertEqual(self.inventory.getTonics()[potionId], 0)
        self.inventory.sendUpdateToAvatarId.assert_any_call(
            self.player.doId, 'stack', [potionId, 0])
        self.inventory.flushPersistedFields()
        stored = dict(self.inventory.sendUpdate.call_args.args[1][0])
        self.assertNotIn(potionId, stored)

    def test_full_selected_stack_is_not_rerolled_or_announced(self):
        self.inventory.stacks[InventoryType.Potion1] = 3
        with patch.object(self.inventory.notify, 'warning') as warning:
            self.reward([0.99, 0.99, 0.0, 0.0])
        warning.assert_not_called()

        self.assertEqual(self.inventory.getStackQuantity(InventoryType.Potion1), 3)
        self.assertEqual(self.inventory.getStackQuantity(InventoryType.Potion5), 0)
        self.assertNotIn(call(self.player.doId, 'stack', [InventoryType.Potion1, 3]),
                         self.inventory.sendUpdateToAvatarId.call_args_list)
        self.assertFalse(any(c.args[0] == 'sendLootMessage'
                             for c in self.player.sendUpdate.call_args_list))
        self.air.systemMessage.assert_not_called()
        self.air.questMgr.enemyDefeated.assert_called_once()

    def test_drop_roll_is_per_eligible_attacker_and_excludes_boundary(self):
        second = makePlayer(doId=43)
        second.inventory = makeInventory()
        second.inventory.ownerId = second.doId
        second.inventory.air = self.air
        second.air = self.air
        second.battleSkillDiary = Mock()
        second.battleSkillDiary.getSkills.return_value = []
        self.air.doId2do[second.doId] = second
        self.air.targetMgr.getAttackers.return_value = [self.player.doId, second.doId]

        with patch.object(EnemyGlobals, 'getGoldDrop', return_value=9), \
                patch.object(LootGlobals, 'getPotionDrop', return_value=InventoryType.Potion2), \
                patch.object(LootGlobals.random, 'random',
                             side_effect=[0.99, 0.99, 0.099, 0.99, 0.99, 0.1]):
            self.manager.rewardAttackers(self.target)

        self.assertEqual(self.inventory.getStackQuantity(InventoryType.Potion2), 1)
        self.assertEqual(second.inventory.getStackQuantity(InventoryType.Potion2), 0)
        self.air.systemMessage.assert_called_once_with(
            PLocalizer.PotionLootMessage % PLocalizer.InventoryTypeNames[InventoryType.Potion2],
            self.player.GetPuppetConnectionChannel(self.player.doId))
        self.assertEqual(self.air.questMgr.enemyDefeated.call_count, 2)

    def test_ineligible_attackers_receive_no_potion(self):
        self.player.isPaid.return_value = False
        self.player.level = Freebooter.FreeOverallLevelCap
        with patch.object(LootGlobals.random, 'random') as roll:
            self.manager.rewardAttacker(self.player, self.target)
            self.manager.rewardAttacker(SimpleNamespace(doId=9), self.target)
            roll.assert_not_called()
        self.assertEqual(self.inventory.getTonics()[InventoryType.Potion1], 0)
        self.air.questMgr.enemyDefeated.assert_not_called()

    def test_attacker_without_inventory_is_not_rewarded(self):
        self.player.getInventory = Mock(return_value=None)
        with patch.object(LootGlobals.random, 'random') as roll:
            self.manager.rewardAttacker(self.player, self.target)
            roll.assert_not_called()
        self.air.questMgr.enemyDefeated.assert_not_called()

    def test_awards_respect_caps_and_existing_uint16_fallback(self):
        potionId = InventoryType.Potion2
        self.inventory.stackLimits[potionId] = 1
        self.inventory.stacks[potionId] = 1
        self.assertFalse(self.inventory.givePotion(potionId))
        self.inventory.stackLimits[potionId] = 2
        self.assertTrue(self.inventory.givePotion(potionId))
        self.assertEqual(self.inventory.getStackQuantity(potionId), 2)

        self.inventory.stackLimits[potionId] = 0
        self.inventory.stacks[potionId] = 65534
        self.assertTrue(self.inventory.givePotion(potionId))
        self.assertEqual(self.inventory.getStackQuantity(potionId), 65535)
        self.assertFalse(self.inventory.givePotion(potionId))
        self.assertEqual(self.air.systemMessage.call_count, 2)
        self.player.sendUpdate.assert_not_called()

    def test_potions_are_named_and_notified_only_to_their_owner(self):
        for potionId in InventoryType.Potions[:-1]:
            with self.subTest(potionId=potionId):
                self.assertTrue(self.inventory.givePotion(potionId))
                self.air.systemMessage.assert_called_with(
                    PLocalizer.PotionLootMessage % PLocalizer.InventoryTypeNames[potionId],
                    self.player.GetPuppetConnectionChannel(self.player.doId))
        self.assertEqual(self.air.systemMessage.call_count, 5)
        self.player.sendUpdate.assert_not_called()

    def test_multiple_owners_receive_only_their_own_potion_messages(self):
        second = makePlayer(doId=43)
        secondInventory = makeInventory()
        secondInventory.ownerId = second.doId
        secondInventory.air = self.air
        self.air.doId2do[second.doId] = second
        self.assertTrue(self.inventory.givePotion(InventoryType.Potion1))
        self.assertTrue(secondInventory.givePotion(InventoryType.Potion5))
        self.assertEqual(self.air.systemMessage.call_args_list, [
            call(PLocalizer.PotionLootMessage % PLocalizer.InventoryTypeNames[InventoryType.Potion1],
                 self.player.GetPuppetConnectionChannel(self.player.doId)),
            call(PLocalizer.PotionLootMessage % PLocalizer.InventoryTypeNames[InventoryType.Potion5],
                 second.GetPuppetConnectionChannel(second.doId)),
        ])

    def test_invalid_items_and_missing_owner_are_not_awarded(self):
        invalidIds = (InventoryType.PorkChunk, InventoryType.ShipRepairKit, 0, None, 'bad')
        missingOwners = (self.player.doId, 0, None)
        with patch.object(self.inventory.notify, 'warning') as warning:
            for itemId in invalidIds:
                self.assertFalse(self.inventory.givePotion(itemId))
            self.air.doId2do.clear()
            for ownerId in missingOwners:
                self.inventory.ownerId = ownerId
                self.assertFalse(self.inventory.givePotion(InventoryType.Potion1))
        self.assertEqual(warning.call_count, len(invalidIds) + len(missingOwners))
        for itemId, log in zip(invalidIds, warning.call_args_list):
            self.assertIn('invalid potion %r' % itemId, log.args[0])
        for ownerId, log in zip(missingOwners, warning.call_args_list[len(invalidIds):]):
            self.assertIn('owner %r' % ownerId, log.args[0])
        self.assertEqual(self.inventory.stacks, {})
        self.air.systemMessage.assert_not_called()
        self.player.sendUpdate.assert_not_called()

    def test_failed_inventory_increment_is_logged_and_not_announced(self):
        with patch.object(self.inventory, 'b_setStackQuantity'), \
                patch.object(self.inventory.notify, 'warning') as warning:
            self.assertFalse(self.inventory.givePotion(InventoryType.Potion1))
        warning.assert_called_once()
        self.assertIn(str(InventoryType.Potion1), warning.call_args.args[0])
        self.air.systemMessage.assert_not_called()

    def test_temporary_inventory_does_not_replace_persistent_potion_count(self):
        potionId = InventoryType.Potion1
        self.inventory.stacks[potionId] = 1
        self.inventory.useTemporaryInventory = True
        self.inventory.temporaryInventory[potionId] = 3
        self.assertTrue(self.inventory.givePotion(potionId))
        self.assertEqual(self.inventory.stacks[potionId], 2)
        self.assertEqual(self.inventory.temporaryInventory[potionId], 3)


if __name__ == '__main__':
    unittest.main()
