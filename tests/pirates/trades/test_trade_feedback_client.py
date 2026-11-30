import builtins
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, call, patch

from panda3d.core import loadPrcFile, loadPrcFileData


class TradeFeedbackClientTests(unittest.TestCase):

    @classmethod
    def setUpClass(cls):
        if not Path('../resources/phase_2/models/textureCards/skillIcons.bam').is_file():
            raise unittest.SkipTest('game resources are required for client feedback tests')

        loadPrcFile('config/general.prc')
        loadPrcFile('config/dev.prc')
        loadPrcFileData('', 'audio-library-name null')
        if not hasattr(builtins, 'base'):
            from direct.showbase.ShowBase import ShowBase
            ShowBase(windowType='none')

        from direct.distributed.PyDatagram import PyDatagram
        from direct.distributed.PyDatagramIterator import PyDatagramIterator
        from panda3d.direct import DCFile
        from otp.distributed.MsgTypes import CLIENTAGENT_SEND_DATAGRAM, STATESERVER_OBJECT_SET_FIELD
        from otp.distributed.OTPInternalRepository import OTPInternalRepository
        from otp.uberdog.RejectCode import RejectCode
        with patch.object(builtins, 'launcher',
                          SimpleNamespace(getAccountServer=lambda: ''), create=True), \
                patch.object(builtins, 'game',
                             SimpleNamespace(name='pirates', process='client'), create=True):
            from otp.distributed.OTPClientRepository import OTPClientRepository
            from pirates.distributed.PiratesClientRepository import PiratesClientRepository
        from pirates.chat.PChatAssistant import PChatAssistant
        from pirates.instance.DistributedMatchMakerUD import DistributedMatchMakerUD
        from pirates.pirate.DistributedPlayerPirate import DistributedPlayerPirate
        from pirates.piratesbase import PLocalizer
        from pirates.piratesgui import PiratesGuiGlobals
        from pirates.piratesgui.LookoutRequestLVL1 import LookoutRequestLVL1
        from pirates.piratesgui.MessageStackPanel import MessageStackPanel
        from pirates.piratesgui.TradePanel import TradePanel
        from pirates.trades.Trade import Trade
        from pirates.trades.TradeAI import TradeAI
        from pirates.uberdog.UberDogGlobals import InventoryType

        cls.PyDatagram = PyDatagram
        cls.PyDatagramIterator = PyDatagramIterator
        cls.CLIENTAGENT_SEND_DATAGRAM = CLIENTAGENT_SEND_DATAGRAM
        cls.STATESERVER_OBJECT_SET_FIELD = STATESERVER_OBJECT_SET_FIELD
        cls.OTPInternalRepository = OTPInternalRepository
        cls.OTPClientRepository = OTPClientRepository
        cls.PiratesClientRepository = PiratesClientRepository
        cls.PChatAssistant = PChatAssistant
        cls.DistributedMatchMakerUD = DistributedMatchMakerUD
        cls.DistributedPlayerPirate = DistributedPlayerPirate
        cls.LookoutRequestLVL1 = LookoutRequestLVL1
        cls.PLocalizer = PLocalizer
        cls.PiratesGuiGlobals = PiratesGuiGlobals
        cls.MessageStackPanel = MessageStackPanel
        cls.TradePanel = TradePanel
        cls.Trade = Trade
        cls.TradeAI = TradeAI
        cls.RejectCode = RejectCode
        cls.InventoryType = InventoryType
        cls.dcFile = DCFile()
        if not cls.dcFile.read('astron/dclass/otp.dc') or not cls.dcFile.read('astron/dclass/pirates.dc'):
            raise RuntimeError('could not load game DC files')

    def setUp(self):
        self.avatar = SimpleNamespace(doId=1, getName=lambda: 'Tester', b_clearTeleportFlag=Mock(),
            guiMgr=SimpleNamespace(messageStack=Mock(), showLookoutPanel=Mock()))
        for obj, name, value in (
                (builtins, 'localAvatar', self.avatar),
                (builtins.base, 'localAvatar', self.avatar),
                (builtins.base, 'cr', SimpleNamespace(
                    avatarFriendsManager=SimpleNamespace(checkIgnored=lambda _: False)))):
            patcher = patch.object(obj, name, value, create=True)
            patcher.start()
            self.addCleanup(patcher.stop)

        self.trade = self.Trade.__new__(self.Trade)
        self.trade.doId = 500
        self.trade.firstAvatarId = 1
        self.trade.secondAvatarId = 2
        self.trade.firstAvatarGiving = []
        self.trade.secondAvatarGiving = []
        self.trade.firstAvatarStatus = 0
        self.trade.secondAvatarStatus = 0
        self.trade.sendUpdate = Mock()
        self.panel = self.TradePanel(self.trade)
        self.addCleanup(self.panel.destroy)

    def test_rejection_events_recover_state_without_adding_notices(self):
        self.panel.addGold()
        self.trade.rejectChangeGiving(self.RejectCode.HAS_NONE_OF_THAT_TYPE)
        self.trade.rejectChangeStatus(self.RejectCode.TRADE_NOT_ACTIVE)
        self.trade.rejectRemoveTrade(123456)

        self.assertIsNone(self.panel.pendingGiving)
        self.avatar.guiMgr.messageStack.addTextMessage.assert_not_called()

        self.panel.destroy()
        self.trade.rejectChangeGiving(self.RejectCode.HAS_NONE_OF_THAT_TYPE)
        self.trade.rejectChangeStatus(self.RejectCode.TRADE_NOT_ACTIVE)
        self.avatar.guiMgr.messageStack.addTextMessage.assert_not_called()

    def test_rejected_offer_does_not_mutate_or_poison_authoritative_offer(self):
        gold = self.InventoryType.GoldInPocket
        self.trade.setFirstAvatarGiving([[gold, 2]])
        self.panel.addGold()
        self.assertEqual(self.trade.firstAvatarGiving, [[gold, 2]])
        self.trade.sendUpdate.assert_called_with('requestChangeGiving', [[[gold, 2], [gold, 1]]])

        self.trade.rejectChangeGiving(self.RejectCode.HAS_NONE_OF_THAT_TYPE)
        self.assertIsNone(self.panel.pendingGiving)
        self.panel.addGold()
        self.trade.sendUpdate.assert_called_with('requestChangeGiving', [[[gold, 2], [gold, 1]]])
        self.assertEqual(self.trade.firstAvatarGiving, [[gold, 2]])

    def test_legacy_optimistic_offer_is_restored_after_rejection(self):
        gold = self.InventoryType.GoldInPocket
        self.trade.setFirstAvatarGiving([[gold, 2]])
        self.panel.ignore('tradeRejectChangeGiving-%s' % self.trade.doId)
        self.trade.getGiving().append([gold, 1])

        inventory = SimpleNamespace(getStackQuantity=lambda _: 2)
        server = self.TradeAI.__new__(self.TradeAI)
        server.air = SimpleNamespace(getAvatarIdFromSender=lambda: 1,
            doId2do={1: SimpleNamespace(getInventory=lambda: inventory)}, systemMessage=Mock(),
            ourChannel=401000000)
        server.doId = self.trade.doId
        server.dclass = self.dcFile.getClassByName('Trade')
        self.trade.dclass = server.dclass
        server.firstAvatarId = 1
        server.secondAvatarId = 2
        server.firstAvatarGiving = [[gold, 2]]
        server.secondAvatarGiving = []
        server.finished = False
        updates = []
        server.air.sendUpdateToChannel = lambda obj, channel, name, args: updates.append(
            obj.dclass.getFieldByName(name).aiFormatUpdate(obj.doId, channel, server.air.ourChannel, args))
        server.requestChangeGiving(self.trade.getGiving())

        self.assertEqual(len(updates), 2)
        for update in updates:
            iterator = self.PyDatagramIterator(update)
            self.assertEqual(iterator.getUint8(), 1)
            self.assertEqual(iterator.getUint64(), server.GetPuppetConnectionChannel(1))
            self.assertEqual(iterator.getUint64(), server.air.ourChannel)
            self.assertEqual(iterator.getUint16(), self.STATESERVER_OBJECT_SET_FIELD)
            self.assertEqual(iterator.getUint32(), self.trade.doId)
            self.trade.dclass.receiveUpdate(self.trade, iterator)
        self.assertEqual(self.trade.getGiving(), [(gold, 2)])
        self.assertEqual(server.firstAvatarGiving, [[gold, 2]])

    def test_rapid_offers_accumulate_until_the_server_accepts_them(self):
        gold = self.InventoryType.GoldInPocket
        self.panel.addGold()
        self.panel.addGold()
        self.assertEqual(self.trade.sendUpdate.call_args_list, [
            call('requestChangeGiving', [[[gold, 1]]]),
            call('requestChangeGiving', [[[gold, 1], [gold, 1]]]),
        ])

        self.trade.setFirstAvatarGiving([[gold, 1]])
        self.assertIsNotNone(self.panel.pendingGiving)
        self.trade.setFirstAvatarGiving([[gold, 2]])
        self.assertIsNone(self.panel.pendingGiving)
        self.panel.addGold()
        self.trade.sendUpdate.assert_called_with('requestChangeGiving', [[[gold, 2], [gold, 1]]])

    def test_normal_status_and_inventory_offer_remain_usable(self):
        gold = self.InventoryType.GoldInPocket
        self.panel.processItem([gold, 5], self.PiratesGuiGlobals.InventoryAdd)
        self.trade.sendUpdate.assert_called_with('requestChangeGiving', [[[gold, 5]]])
        self.trade.setFirstAvatarGiving([[gold, 5]])
        self.panel.toggleReady()
        self.trade.sendUpdate.assert_called_with('requestChangeStatus', [True])
        self.trade.setFirstAvatarStatus(1)
        self.panel.toggleReady()
        self.trade.sendUpdate.assert_called_with('requestChangeStatus', [False])
        self.avatar.guiMgr.messageStack.addTextMessage.assert_not_called()

    def makeSystemMessageReceiver(self):
        stack = self.MessageStackPanel(parent=builtins.base.a2dBottomLeft)
        self.addCleanup(stack.destroy)
        self.avatar.guiMgr.messageStack = stack
        assistant = self.PChatAssistant()
        client = SimpleNamespace(notify=Mock(), systemMessageSfx=None)
        client.notify.getDebug.return_value = False
        client.handleSystemMessage = lambda di: self.PiratesClientRepository.handleSystemMessage(client, di)
        air = self.OTPInternalRepository.__new__(self.OTPInternalRepository)
        air.ourChannel = 401000000
        air.writeServerEvent = Mock()
        air.send = Mock()
        return air, client, assistant, stack

    def dispatchSystemMessage(self, datagram, client, assistant, avatarId):
        iterator = self.PyDatagramIterator(datagram)
        self.assertEqual(iterator.getUint8(), 1)
        self.assertEqual(iterator.getUint64(), self.TradeAI.GetPuppetConnectionChannel(None, avatarId))
        iterator.getUint64()
        self.assertEqual(iterator.getUint16(), self.CLIENTAGENT_SEND_DATAGRAM)
        payload = self.PyDatagram()
        payload.appendData(iterator.getBlob())
        clientIterator = self.PyDatagramIterator(payload)
        messageType = clientIterator.getUint16()
        self.assertEqual(messageType, 10)
        client.getMsgType = lambda: messageType
        with patch.object(builtins.base, 'chatAssistant', assistant, create=True):
            self.OTPClientRepository.handleDatagram(client, clientIterator)

    def test_trade_rejections_show_one_notice_with_interleaved_message(self):
        cases = (
            ('d_rejectChangeGiving', 'tradeRejectChangeGiving', self.RejectCode.HAS_NONE_OF_THAT_TYPE,
             self.PLocalizer.TradeOfferNotOwned),
            ('d_rejectChangeStatus', 'tradeRejectChangeStatus', self.RejectCode.TRADE_NOT_ACTIVE,
             self.PLocalizer.TradeNotActive),
            ('d_rejectRemoveTrade', 'rejectRemoveTrade', self.RejectCode.NOT_YOUR_TRADE,
             self.PLocalizer.TradeRemoveNotYours),
            ('d_rejectRemoveTrade', 'rejectRemoveTrade', 123456, self.PLocalizer.TradeRemoveRejected),
        )
        dclass = self.dcFile.getClassByName('Trade')
        self.trade.dclass = dclass
        for rebuilt in (True, False):
            for method, event, reason, expected in cases:
                with self.subTest(rebuilt=rebuilt, method=method, reason=reason):
                    if not rebuilt:
                        self.panel.ignore('%s-%s' % (event, self.trade.doId))
                    air, client, assistant, stack = self.makeSystemMessageReceiver()
                    server = self.TradeAI.__new__(self.TradeAI)
                    server.air = air
                    server.doId = self.trade.doId
                    updates = []
                    server.sendUpdateToAvatarId = lambda avatarId, name, args: updates.append(
                        dclass.getFieldByName(name).aiFormatUpdate(
                            self.trade.doId, server.GetPuppetConnectionChannel(avatarId), air.ourChannel, args))

                    if rebuilt and method == 'd_rejectChangeGiving':
                        self.panel.addGold()
                        self.assertIsNotNone(self.panel.pendingGiving)
                    getattr(server, method)(1, reason)
                    self.assertEqual(len(updates), 1)
                    self.dispatchSystemMessage(air.send.call_args.args[0], client, assistant, 1)
                    stack.addTextMessage('Another notification')

                    iterator = self.PyDatagramIterator(updates[0])
                    self.assertEqual(iterator.getUint8(), 1)
                    self.assertEqual(iterator.getUint64(), server.GetPuppetConnectionChannel(1))
                    self.assertEqual(iterator.getUint64(), air.ourChannel)
                    self.assertEqual(iterator.getUint16(), self.STATESERVER_OBJECT_SET_FIELD)
                    self.assertEqual(iterator.getUint32(), self.trade.doId)
                    dclass.receiveUpdate(self.trade, iterator)

                    if rebuilt and method == 'd_rejectChangeGiving':
                        self.assertIsNone(self.panel.pendingGiving)
                    texts = [message['text'] for message in stack.msgStack]
                    self.assertEqual(texts.count(expected), 1, texts)
                    self.assertEqual([message.body for message in assistant.historyOpen], [expected])

    def test_rejection_before_system_notice_does_not_duplicate_it(self):
        air, client, assistant, stack = self.makeSystemMessageReceiver()
        server = self.TradeAI.__new__(self.TradeAI)
        server.air = air
        server.sendUpdateToAvatarId = Mock()
        server.d_rejectChangeGiving(1, self.RejectCode.HAS_NONE_OF_THAT_TYPE)

        self.panel.addGold()
        self.trade.rejectChangeGiving(self.RejectCode.HAS_NONE_OF_THAT_TYPE)
        self.assertIsNone(self.panel.pendingGiving)
        stack.addTextMessage('Another notification')
        self.dispatchSystemMessage(air.send.call_args.args[0], client, assistant, 1)

        texts = [message['text'] for message in stack.msgStack]
        self.assertEqual(texts.count(self.PLocalizer.TradeOfferNotOwned), 1, texts)
        server.sendUpdateToAvatarId.assert_called_once_with(
            1, 'rejectChangeGiving', [self.RejectCode.HAS_NONE_OF_THAT_TYPE])

    def test_lookout_failure_keeps_legacy_field_and_displays_system_reason(self):
        air, client, assistant, stack = self.makeSystemMessageReceiver()
        mm = self.DistributedMatchMakerUD.__new__(self.DistributedMatchMakerUD)
        mm.air = air
        avatarDclass = self.dcFile.getClassByName('DistributedPlayerPirate')
        updates = []
        mm.sendUpdateToAvatar = lambda avatarId, name, args: updates.append(
            avatarDclass.getFieldByName(name).aiFormatUpdate(
                avatarId, mm.GetPuppetConnectionChannel(avatarId), air.ourChannel, args))
        mm.d_lookoutMatchFailed(1, False, self.PLocalizer.LookoutUnsupportedMode)

        page = SimpleNamespace(currMode=self.PiratesGuiGlobals.SEARCH_MODE, searchParams={'cat': 'PvP'},
            setSearchActive=Mock(), updateMode=Mock(), guiMgr=self.avatar.guiMgr,
            confirmMsg=None, invitedTimedOut=Mock())
        page.matchFailed = lambda restart: self.LookoutRequestLVL1.matchFailed(page, restart)
        self.avatar.guiMgr.lookoutPage = page
        self.avatar.lookoutMatchFailed = lambda restart: self.DistributedPlayerPirate.lookoutMatchFailed(
            self.avatar, restart)
        self.assertEqual(len(updates), 1)
        iterator = self.PyDatagramIterator(updates[0])
        self.assertEqual(iterator.getUint8(), 1)
        self.assertEqual(iterator.getUint64(), mm.GetPuppetConnectionChannel(1))
        self.assertEqual(iterator.getUint64(), air.ourChannel)
        self.assertEqual(iterator.getUint16(), self.STATESERVER_OBJECT_SET_FIELD)
        self.assertEqual(iterator.getUint32(), 1)
        avatarDclass.receiveUpdate(self.avatar, iterator)
        page.setSearchActive.assert_called_once_with(False)
        self.dispatchSystemMessage(air.send.call_args.args[0], client, assistant, 1)
        self.assertIn(self.PLocalizer.LookoutUnsupportedMode, [msg['text'] for msg in stack.msgStack])
        self.assertEqual(assistant.historyOpen[0].body, self.PLocalizer.LookoutUnsupportedMode)

    def test_invite_timeout_preserves_existing_solo_and_party_responses(self):
        for requiresInvitees in (False, True):
            with self.subTest(requiresInvitees=requiresInvitees):
                page = SimpleNamespace(invitesParams=[1, 2, [], []],
                    currentInviteRequiresInvitees=lambda: requiresInvitees,
                    requestInvitesResponse=Mock(), restoreOrCancelSearch=Mock())
                messages = Mock()
                player = SimpleNamespace(guiMgr=SimpleNamespace(lookoutPage=page, messageStack=messages))
                self.DistributedPlayerPirate.requestInvitesResp(player, [], 1)
                if requiresInvitees:
                    page.restoreOrCancelSearch.assert_called_once_with()
                    page.requestInvitesResponse.assert_not_called()
                else:
                    page.requestInvitesResponse.assert_called_once_with([])
                    page.restoreOrCancelSearch.assert_not_called()
                messages.addTextMessage.assert_called_once_with(
                    self.PLocalizer.LookoutInviteFail % 1, icon=('lookout', None))


if __name__ == '__main__':
    unittest.main()
