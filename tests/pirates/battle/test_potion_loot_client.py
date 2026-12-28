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
        from direct.distributed.PyDatagram import PyDatagram
        from direct.distributed.PyDatagramIterator import PyDatagramIterator
        import pirates.pirate.LocalPirate
        from otp.distributed.MsgTypes import CLIENTAGENT_SEND_DATAGRAM
        with patch.object(builtins, 'launcher',
                          SimpleNamespace(getAccountServer=lambda: ''), create=True), \
                patch.object(builtins, 'game',
                             SimpleNamespace(name='pirates', process='client'), create=True):
            from otp.distributed.OTPClientRepository import OTPClientRepository
            from pirates.distributed.PiratesClientRepository import PiratesClientRepository
        from otp.distributed.OTPInternalRepository import OTPInternalRepository
        from pirates.chat.PChatAssistant import PChatAssistant
        from pirates.economy import EconomyGlobals
        from pirates.piratesbase import PLocalizer
        from pirates.piratesgui.CombatTray import TonicButton
        from pirates.piratesgui.GuiManager import GuiManager
        from pirates.piratesgui.LootPopupPanel import LootPopupPanel
        from pirates.piratesgui.MessageStackPanel import MessageStackPanel
        from pirates.piratesgui.WeaponPage import WeaponPage
        from pirates.piratesbase import PiratesGlobals
        from pirates.quest import QuestConstants
        from pirates.uberdog.DistributedInventory import DistributedInventory
        from pirates.uberdog.DistributedInventoryBase import DistributedInventoryBase
        from pirates.uberdog.UberDogGlobals import InventoryType
        from tests.pirates.pirate.test_player_pirate_ai import makePlayer
        from tests.pirates.uberdog.test_inventory_persistence_ai import makeInventory

        cls.DirectObject = DirectObject
        cls.PyDatagram = PyDatagram
        cls.PyDatagramIterator = PyDatagramIterator
        cls.CLIENTAGENT_SEND_DATAGRAM = CLIENTAGENT_SEND_DATAGRAM
        cls.OTPClientRepository = OTPClientRepository
        cls.OTPInternalRepository = OTPInternalRepository
        cls.PChatAssistant = PChatAssistant
        cls.PiratesClientRepository = PiratesClientRepository
        cls.EconomyGlobals = EconomyGlobals
        cls.PLocalizer = PLocalizer
        cls.TonicButton = TonicButton
        cls.GuiManager = GuiManager
        cls.LootPopupPanel = LootPopupPanel
        cls.MessageStackPanel = MessageStackPanel
        cls.WeaponPage = WeaponPage
        cls.PiratesGlobals = PiratesGlobals
        cls.QuestConstants = QuestConstants
        cls.DistributedInventory = DistributedInventory
        cls.DistributedInventoryBase = DistributedInventoryBase
        cls.InventoryType = InventoryType
        cls.makePlayer = staticmethod(makePlayer)
        cls.makeInventory = staticmethod(makeInventory)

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

    def test_released_client_receives_targeted_potion_notification(self):
        air = self.OTPInternalRepository.__new__(self.OTPInternalRepository)
        air.ourChannel = 401000000
        air.writeServerEvent = Mock()
        air.send = Mock()
        player = self.makePlayer(doId=42)
        air.doId2do = {player.doId: player}
        inventory = self.makeInventory()
        inventory.air = air
        inventory.ownerId = player.doId
        potionId = self.InventoryType.Potion3
        with patch.object(builtins, 'taskMgr', Mock()):
            self.assertTrue(inventory.givePotion(potionId))
            inventory.flushPersistedFields()
        self.assertEqual(dict(inventory.sendUpdate.call_args.args[1][0])[potionId], 1)
        player.sendUpdate.assert_not_called()

        inventory.sendUpdateToAvatarId.assert_called_once_with(
            player.doId, 'stack', [potionId, 1])
        clientInventory = self.DistributedInventory.__new__(self.DistributedInventory)
        self.DistributedInventoryBase.__init__(clientInventory, None)
        clientInventory.doId = inventory.doId
        clientInventory.ownerId = player.doId
        clientInventory.stack(*inventory.sendUpdateToAvatarId.call_args.args[2])
        self.assertEqual(clientInventory.getTonics()[potionId], 1)

        datagram = air.send.call_args.args[0]
        iterator = self.PyDatagramIterator(datagram)
        self.assertEqual(iterator.getUint8(), 1)
        self.assertEqual(iterator.getUint64(), player.GetPuppetConnectionChannel(player.doId))
        self.assertEqual(iterator.getUint64(), air.ourChannel)
        self.assertEqual(iterator.getUint16(), self.CLIENTAGENT_SEND_DATAGRAM)
        payload = self.PyDatagram()
        payload.appendData(iterator.getBlob())
        clientIterator = self.PyDatagramIterator(payload)
        messageType = clientIterator.getUint16()
        self.assertEqual(messageType, 10)

        messageStack = self.MessageStackPanel(parent=builtins.base.a2dBottomLeft)
        self.addCleanup(messageStack.destroy)
        self.avatar.guiMgr = SimpleNamespace(messageStack=messageStack)
        assistant = self.PChatAssistant()
        client = SimpleNamespace(notify=Mock(), systemMessageSfx=None)
        client.notify.getDebug.return_value = False
        client.getMsgType = lambda: messageType
        client.handleSystemMessage = lambda di: self.PiratesClientRepository.handleSystemMessage(client, di)
        with patch.object(builtins.base, 'chatAssistant', assistant, create=True):
            # The released client uses this same system-message dispatch.
            self.OTPClientRepository.handleDatagram(client, clientIterator)
        text = self.PLocalizer.PotionLootMessage % self.PLocalizer.InventoryTypeNames[potionId]
        self.assertEqual(messageStack.msgStack[0]['text'], text)
        self.assertEqual(assistant.historyOpen[0].body, text)

    def test_collection_and_cargo_popups_still_render(self):
        panel = self.LootPopupPanel()
        self.addCleanup(panel.destroy)
        collectionId = self.InventoryType.Collection_Set3_Part2
        panel.showLoot(plunder=[self.EconomyGlobals.ItemId.CARGO_CRATE], collect=collectionId)
        self.assertEqual(len(panel.loot), 2)
        self.assertIn(self.PLocalizer.Collections[collectionId], panel.loot[1]['text'])

    def test_quest_item_notifications_use_localized_singular_and_plural_forms(self):
        messages = []
        manager = SimpleNamespace(
            tutorialStatus=self.PiratesGlobals.TUT_GOT_SEACHEST,
            messageStack=SimpleNamespace(
                addTextMessage=lambda text, icon=None: messages.append((text, icon))),
            createProgressMsg=Mock())
        quest = SimpleNamespace(getProgressMsg=lambda: ('', None))
        notes = self.QuestConstants.QuestItemNotification

        cases = (
            (162, notes.AlreadyFound,
             'Enough The First Medal of Port Royal have already been acquired.'),
            (174, notes.InvalidAttempt,
             'The hidden coins map for Fort Charles are not found here. Look elsewhere.'),
            (0, notes.ProgressMadeGoalMet, 'a key acquired. Quest Complete!'),
            (0, notes.ProgressMadeGoalUnmet, 'a key acquired. Quest Updated.'),
            (0, notes.ValidAttempt, 'Checking for a key... not found.'),
        )
        for item, note, expected in cases:
            messages.clear()
            self.GuiManager.showQuestItemNotifyText(manager, quest, item, note)
            self.assertEqual(messages, [(expected, ('quests', None))])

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
