import builtins
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

from direct.showbase.Loader import Loader
from panda3d.core import loadPrcFile, loadPrcFileData

class PotionLootClientTests(unittest.TestCase):

    @classmethod
    def setUpClass(cls):
        if getattr(Loader.loadFont, '__module__', '') != 'direct.showbase.Loader':
            raise unittest.SkipTest('real GUI loader is required; run this module separately')
        if not Path('../resources/phase_2/etc/WeaponGlobals.pkl').is_file() or not \
                Path('../resources/phase_2/models/textureCards/skillIcons.bam').is_file():
            raise unittest.SkipTest('game resources are required for client loot tests')

        loadPrcFile('config/general.prc')
        loadPrcFile('config/dev.prc')
        loadPrcFileData('', 'audio-library-name null')

        if not hasattr(builtins, 'base'):
            from direct.showbase.ShowBase import ShowBase
            ShowBase(windowType='none')

        from direct.showbase.DirectObject import DirectObject
        import pirates.pirate.LocalPirate
        from pirates.economy import EconomyGlobals
        from pirates.pirate.DistributedPlayerPirate import DistributedPlayerPirate
        from pirates.piratesbase import PLocalizer
        from pirates.piratesgui.CombatTray import TonicButton
        from pirates.piratesgui.GuiManager import GuiManager
        from pirates.piratesgui.LootPopupPanel import LootPopupPanel
        from pirates.piratesgui.WeaponPage import WeaponPage
        from pirates.uberdog.DistributedInventory import DistributedInventory
        from pirates.uberdog.DistributedInventoryBase import DistributedInventoryBase
        from pirates.uberdog.UberDogGlobals import InventoryType

        cls.DirectObject = DirectObject
        cls.EconomyGlobals = EconomyGlobals
        cls.DistributedPlayerPirate = DistributedPlayerPirate
        cls.PLocalizer = PLocalizer
        cls.TonicButton = TonicButton
        cls.GuiManager = GuiManager
        cls.LootPopupPanel = LootPopupPanel
        cls.WeaponPage = WeaponPage
        cls.DistributedInventory = DistributedInventory
        cls.DistributedInventoryBase = DistributedInventoryBase
        cls.InventoryType = InventoryType

    def setUp(self):
        self.avatar = SimpleNamespace(
            style=SimpleNamespace(getGender=lambda: 'm'),
            getInventory=lambda: SimpleNamespace(getStackQuantity=lambda _: 0),
        )
        local = patch.object(builtins, 'localAvatar', self.avatar, create=True)
        local.start()
        self.addCleanup(local.stop)
        avatar = patch.object(builtins.base, 'localAvatar', self.avatar, create=True)
        avatar.start()
        self.addCleanup(avatar.stop)

    def test_potion_loot_message_shows_each_name_and_icon(self):
        panel = self.LootPopupPanel()
        self.addCleanup(panel.destroy)
        self.avatar.guiMgr = SimpleNamespace(messageStack=SimpleNamespace(showLoot=panel.showLoot))
        for potionId in self.InventoryType.Potions[:-1]:
            with self.subTest(potionId=potionId):
                self.DistributedPlayerPirate.sendLootMessage(None, potionId)
                self.assertEqual(len(panel.loot), 1)
                self.assertEqual(panel.loot[0]['text'], self.PLocalizer.InventoryTypeNames[potionId])
                self.assertFalse(panel.loot[0]['geom'].isEmpty())

    def test_collection_and_cargo_popups_still_render(self):
        panel = self.LootPopupPanel()
        self.addCleanup(panel.destroy)
        collectionId = self.InventoryType.Collection_Set3_Part2
        panel.showLoot(plunder=[self.EconomyGlobals.ItemId.CARGO_CRATE], collect=collectionId)
        self.assertEqual(len(panel.loot), 2)
        self.assertIn(self.PLocalizer.Collections[collectionId], panel.loot[1]['text'])

    def test_stack_updates_refresh_tonic_buttons_on_gain_and_use(self):
        inventory = self.DistributedInventory.__new__(self.DistributedInventory)
        self.DistributedInventoryBase.__init__(inventory, None)
        inventory.doId = 5000
        inventory.ownerId = 42
        inventory.isReady = lambda: True
        self.avatar.getInventory = lambda: inventory
        self.avatar.getMaxHp = lambda: 100
        self.avatar.getHp = lambda: 20
        potionId = self.InventoryType.Potion2
        button = Mock()
        page = SimpleNamespace(tonicButtons={potionId: button})
        page.updateTonics = lambda: self.WeaponPage.updateTonics(page)
        gui = SimpleNamespace(combatTray=Mock(), weaponPage=page)
        self.avatar.guiMgr = gui
        listener = self.DirectObject()
        self.addCleanup(listener.ignoreAll)
        listener.accept('inventoryQuantity-%s-%s' % (inventory.doId, potionId),
                        self.GuiManager.updateTonic, extraArgs=[gui])

        inventory.stack(potionId, 1)
        button.updateQuantity.assert_called_with(1)
        button.checkAmount.assert_called()
        self.assertEqual(inventory.getTonics()[potionId], 1)
        self.assertEqual(self.TonicButton.getBestTonic(None), potionId)
        self.TonicButton.callback(None, potionId)
        gui.combatTray.trySkill.assert_called_once_with(self.InventoryType.UseItem, potionId, 0)
        inventory.stack(potionId, 0)
        button.updateQuantity.assert_called_with(0)
        self.assertEqual(inventory.getTonics()[potionId], 0)
        self.assertEqual(gui.combatTray.updateBestTonic.call_count, 2)


if __name__ == '__main__':
    unittest.main()
