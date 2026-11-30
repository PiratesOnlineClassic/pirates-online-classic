import unittest
from types import SimpleNamespace
from unittest.mock import Mock

from panda3d.core import loadPrcFile, loadPrcFileData

loadPrcFile('config/dev.prc')
loadPrcFileData('', 'audio-library-name null')

# reuse the WeaponGlobals fallback used by the battle tests
from tests.pirates.battle import test_battle_npc_ai  # noqa: F401

from pirates.distributed import InteractGlobals
from pirates.npc.DistributedNPCTownfolkAI import DistributedNPCTownfolkAI
from pirates.pirate import AvatarTypes


class TownfolkRespecTests(unittest.TestCase):

    def test_respec_options_are_handled_by_the_trainer(self):
        avatar = SimpleNamespace(doId=42)
        inventory = Mock()
        npc = DistributedNPCTownfolkAI.__new__(DistributedNPCTownfolkAI)
        npc.air = SimpleNamespace(doId2do={42: avatar}, getAvatarIdFromSender=lambda: 42,
            inventoryManager=SimpleNamespace(getInventory=lambda avatarId: inventory))
        npc.avatarType = AvatarTypes.Trainer
        npc.handleRespec = Mock()

        npc.selectOption(InteractGlobals.RESPEC_DOLL)
        npc.handleRespec.assert_called_once_with(avatar, inventory, InteractGlobals.RESPEC_DOLL)

        npc.handleRespec.reset_mock()
        npc.selectOption(InteractGlobals.CANCEL)
        npc.handleRespec.assert_not_called()

    def test_failed_respec_notifies_the_requesting_avatar(self):
        avatar = SimpleNamespace(doId=42, GetPuppetConnectionChannel=lambda doId: doId + 1000)
        inventory = Mock()
        npc = DistributedNPCTownfolkAI.__new__(DistributedNPCTownfolkAI)
        npc.air = SimpleNamespace(doId2do={42: avatar}, getAvatarIdFromSender=lambda: 42,
            inventoryManager=SimpleNamespace(getInventory=lambda avatarId: inventory),
            systemMessage=Mock())
        npc.handleRespec = Mock(return_value=False)

        npc.selectOption(InteractGlobals.RESPEC_DOLL)

        npc.air.systemMessage.assert_called_once()
        message, channel = npc.air.systemMessage.call_args.args
        self.assertIn('retrain', message)
        self.assertEqual(channel, 1042)

        npc.air.systemMessage.reset_mock()
        npc.handleRespec.return_value = True
        npc.selectOption(InteractGlobals.RESPEC_DOLL)
        npc.air.systemMessage.assert_not_called()

        npc.air.inventoryManager.getInventory = Mock(return_value=None)
        npc.selectOption(InteractGlobals.RESPEC_DOLL)
        npc.air.systemMessage.assert_called_once()


if __name__ == '__main__':
    unittest.main()
