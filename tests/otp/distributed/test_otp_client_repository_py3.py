import builtins
import unittest
from types import SimpleNamespace
from unittest.mock import Mock

from panda3d.core import loadPrcFile, loadPrcFileData

loadPrcFile('config/dev.prc')
loadPrcFileData('', 'audio-library-name null')
if not hasattr(builtins, 'base'):
    from direct.showbase.ShowBase import ShowBase
    ShowBase(windowType='none')

# The login modules read the launcher and game at import time.
_addedBuiltins = []
for _name, _make in (('launcher', lambda: __import__('pirates.launcher.PiratesDummyLauncher', fromlist=['x']).PiratesDummyLauncher()),
                     ('game', lambda: SimpleNamespace(name='pirates', process='client'))):
    if not hasattr(builtins, _name):
        setattr(builtins, _name, _make())
        _addedBuiltins.append(_name)

try:
    from otp.distributed.OTPClientRepository import OTPClientRepository
except ImportError:  # libotp is not part of the repository
    OTPClientRepository = None
finally:
    for _name in _addedBuiltins:
        delattr(builtins, _name)


@unittest.skipIf(OTPClientRepository is None, 'OTPClientRepository needs libotp')
class LeakDetectionTests(unittest.TestCase):
    # Logging out runs the leak detectors, which used Disney's Python task
    # manager (taskMgr.taskList), base.GarbageCollectTaskName and an unimported
    # CConnectionRepository.

    def test_detect_leaked_tasks(self):
        name = 'test-leaked-task'
        taskMgr.add(lambda task: task.cont, name)
        try:
            self.assertGreaterEqual(OTPClientRepository.detectLeakedTasks(SimpleNamespace(notify=Mock())), 1)
        finally:
            taskMgr.remove(name)

    def test_detect_leaked_events(self):
        OTPClientRepository.detectLeakedEvents(SimpleNamespace(notify=Mock()))


@unittest.skipIf(OTPClientRepository is None, 'OTPClientRepository needs libotp')
class PendingGenerateTests(unittest.TestCase):
    # Objects that arrive while an interest is still opening are held until the
    # interest is done. A ship that sails out of view before it's parts arrive
    # removes it's parts interest, those parts must not be generated afterwards.

    def makeRepository(self, interest):
        from direct.distributed.DoInterestManager import DoInterestManager
        from panda3d.core import Datagram
        cr = OTPClientRepository.__new__(OTPClientRepository)
        cr._OTPClientRepository__pendingGenerates = {7: [(500, 400, 2, 1, Datagram(b'\0' * 16), [])]}
        cr._OTPClientRepository__pendingMessages = {7: []}
        cr._OTPClientRepository__doId2pendingInterest = {500: 7}
        cr._OTPClientRepository__orphanGenerates = {}
        cr._OTPClientRepository__doGenerate = Mock()
        cr.doId2do = {}
        cr._interests = {7: interest} if interest else {}
        return cr

    def playBack(self, cr):
        cr._OTPClientRepository__playBackGenerates(7)

    def test_generates_play_back_when_the_interest_completes(self):
        cr = self.makeRepository(SimpleNamespace(isPendingDelete=lambda: False))
        self.playBack(cr)
        cr._OTPClientRepository__doGenerate.assert_called_once()
        self.assertEqual(cr._OTPClientRepository__doId2pendingInterest, {})

    def test_generates_are_dropped_for_a_removed_interest(self):
        for interest in (None, SimpleNamespace(isPendingDelete=lambda: True)):
            cr = self.makeRepository(interest)
            self.playBack(cr)
            cr._OTPClientRepository__doGenerate.assert_not_called()
            self.assertEqual(cr._OTPClientRepository__pendingGenerates, {})
            self.assertEqual(cr._OTPClientRepository__pendingMessages, {})
            self.assertEqual(cr._OTPClientRepository__doId2pendingInterest, {})

    def receiveGenerate(self, interests):
        from panda3d.core import Datagram, DatagramIterator
        cr = OTPClientRepository.__new__(OTPClientRepository)
        cr._OTPClientRepository__doGenerate = Mock()
        cr._OTPClientRepository__orphanGenerates = {}
        cr._OTPClientRepository__pendingMessages = {}
        cr._OTPClientRepository__doId2pendingInterest = {}
        cr._interests = interests
        dg = Datagram()
        for value in (500, 400, 2):
            dg.addUint32(value)
        dg.addUint16(1)
        cr.handleGenerateWithRequired(DatagramIterator(dg))
        return cr._OTPClientRepository__doGenerate

    def makeInterest(self, pendingDelete):
        return SimpleNamespace(parentId=400, zoneIdList=[2], events=[], isPendingDelete=lambda: pendingDelete)

    def test_generate_for_a_removing_interest_is_dropped(self):
        # the server sent a ship's sail just before it saw us remove the ship's interest:
        self.receiveGenerate({7: self.makeInterest(True)}).assert_not_called()

    def test_generate_for_another_open_interest_still_happens(self):
        doGenerate = self.receiveGenerate({7: self.makeInterest(True), 8: self.makeInterest(False)})
        doGenerate.assert_called_once()
        self.assertEqual(doGenerate.call_args[0][:4], (500, 400, 2, 1))

    def test_interest_done_replayed_after_deferred_generates_releases_pending_objects(self):
        from direct.distributed.MsgTypes import (
            CLIENT_DONE_INTEREST_RESP,
            CLIENT_ENTER_OBJECT_REQUIRED_OTHER,
        )
        from panda3d.core import Datagram, DatagramIterator

        cr = OTPClientRepository.__new__(OTPClientRepository)
        deferredDoId = 600
        cr.deferredGenerates = [(CLIENT_ENTER_OBJECT_REQUIRED_OTHER, deferredDoId)]
        cr.deferredDoIds = {
            deferredDoId: ((400, 1, 2, deferredDoId, DatagramIterator(Datagram())), True, None, [])}
        cr.doGenerate = Mock()
        calls = []
        pendingDatagram = Datagram()
        pendingDatagram.addUint16(0)
        pendingDatagram.addUint32(500)
        pendingDatagram.addUint32(400)
        pendingDatagram.addUint32(2)
        pendingDatagram.addUint16(1)
        pendingGenerate = (500, 400, 2, 1, pendingDatagram, False)
        cr._interests = {9: SimpleNamespace(
            isPendingDelete=lambda: False,
            events=['connector-500'])}
        cr._OTPClientRepository__pendingGenerates = {9: [pendingGenerate]}
        cr._OTPClientRepository__pendingMessages = {}
        cr._OTPClientRepository__doId2pendingInterest = {500: 9}
        cr._OTPClientRepository__doGenerate = Mock(side_effect=lambda *args: calls.append(('generate', args[0])))
        cr.handleInterestDoneMessage = Mock(side_effect=lambda di: calls.append(('done', di.getUint32())))

        dg = Datagram()
        dg.addUint32(77)  # context
        dg.addUint16(9)   # interest handle
        cr.gotInterestDoneMessage(DatagramIterator(dg))
        self.assertEqual(len(cr.deferredGenerates), 2)

        msgType, extra = cr.deferredGenerates.pop(0)
        cr.replayDeferredGenerate(msgType, extra)
        msgType, extra = cr.deferredGenerates.pop(0)
        cr.replayDeferredGenerate(msgType, extra)

        self.assertEqual(calls, [('generate', 500), ('done', 77)])
        cr.doGenerate.assert_called_once()
        self.assertNotIn(9, cr._OTPClientRepository__pendingGenerates)

    def test_removed_interest_rehomes_generate_and_messages_to_reopened_same_zone(self):
        from direct.distributed.MsgTypes import (
            CLIENT_ENTER_OBJECT_REQUIRED,
            CLIENT_OBJECT_SET_FIELD,
        )
        from panda3d.core import Datagram, DatagramIterator

        class Interest:
            def __init__(self, parentId, zoneId, pendingDelete, events):
                self.parentId = parentId
                self.zoneIdList = zoneId
                self._pendingDelete = pendingDelete
                self.events = events

            def isPendingDelete(self):
                return self._pendingDelete

        cr = OTPClientRepository.__new__(OTPClientRepository)
        cr.deferredGenerates = []
        cr._interests = {7: Interest(400, 12746, False, ['connector-old'])}
        cr._OTPClientRepository__pendingGenerates = {}
        cr._OTPClientRepository__pendingMessages = {}
        cr._OTPClientRepository__doId2pendingInterest = {}
        cr._OTPClientRepository__doGenerate = Mock()
        cr.doId2do = {}
        cr._OTPClientRepository__orphanGenerates = {}
        cr.handler = None
        cr.handleMessageType = Mock()

        doId = 500
        generate = Datagram()
        generate.addUint16(CLIENT_ENTER_OBJECT_REQUIRED)
        generate.addUint32(doId)
        generate.addUint32(400)
        generate.addUint32(12746)
        generate.addUint16(1)
        di = DatagramIterator(generate)
        di.getUint16()
        cr.handleGenerateWithRequired(di)

        cr._interests[7]._pendingDelete = True
        cr._interests[8] = Interest(400, 12746, False, ['connector-new'])

        # The replacement interest can receive its own copy of the same object
        # before the old operation finishes. It must still be generated once.
        generate = Datagram()
        generate.addUint16(CLIENT_ENTER_OBJECT_REQUIRED)
        generate.addUint32(doId)
        generate.addUint32(400)
        generate.addUint32(12746)
        generate.addUint16(1)
        di = DatagramIterator(generate)
        di.getUint16()
        cr.handleGenerateWithRequired(di)

        cr._OTPClientRepository__pendingMessages[7] = []
        update = Datagram()
        update.addUint16(CLIENT_OBJECT_SET_FIELD)
        update.addUint32(doId)
        update.addUint16(1)
        update.addString('new-link-state')
        cr._OTPClientRepository__pendingMessages[7].append(update)

        cr.handleInterestDoneMessage = Mock()
        doneOld = Datagram()
        doneOld.addUint32(70)
        doneOld.addUint16(7)
        cr.gotInterestDoneMessage(DatagramIterator(doneOld))

        pendingGenerates = cr._OTPClientRepository__pendingGenerates
        pendingMessages = cr._OTPClientRepository__pendingMessages
        self.assertEqual([g[0] for g in pendingGenerates[8]], [doId])
        self.assertEqual(cr._OTPClientRepository__doId2pendingInterest[doId], 8)
        self.assertEqual(pendingMessages[8], [update])
        self.assertNotIn(7, pendingGenerates)
        self.assertNotIn(7, pendingMessages)

        doneNew = Datagram()
        doneNew.addUint32(80)
        doneNew.addUint16(8)
        cr.gotInterestDoneMessage(DatagramIterator(doneNew))
        cr._OTPClientRepository__doGenerate.assert_called_once()
        self.assertEqual(cr.handleMessageType.call_count, 1)
        self.assertEqual(cr.handleMessageType.call_args[0][0], CLIENT_OBJECT_SET_FIELD)

    def test_reopened_interest_generate_discards_preceding_messages(self):
        from direct.distributed.MsgTypes import (
            CLIENT_ENTER_OBJECT_REQUIRED,
            CLIENT_OBJECT_LEAVING,
            CLIENT_OBJECT_SET_FIELD,
        )
        from panda3d.core import Datagram, DatagramIterator

        class Interest:
            def __init__(self, pendingDelete, events):
                self.parentId = 400
                self.zoneIdList = 12746
                self.pendingDelete = pendingDelete
                self.events = events

            def isPendingDelete(self):
                return self.pendingDelete

        cr = OTPClientRepository.__new__(OTPClientRepository)
        cr.deferredGenerates = []
        cr._interests = {7: Interest(False, ['old'])}
        cr._OTPClientRepository__pendingGenerates = {}
        cr._OTPClientRepository__pendingMessages = {}
        cr._OTPClientRepository__doId2pendingInterest = {}
        cr._OTPClientRepository__orphanGenerates = {}
        cr.doId2do = {}
        cr.handler = None
        cr.handleMessageType = Mock()
        doId = 500

        def receiveGenerate():
            dg = Datagram()
            dg.addUint16(CLIENT_ENTER_OBJECT_REQUIRED)
            dg.addUint32(doId)
            dg.addUint32(400)
            dg.addUint32(12746)
            dg.addUint16(1)
            di = DatagramIterator(dg)
            di.getUint16()
            cr.handleGenerateWithRequired(di)

        def receiveMessage(msgType, objectId=doId):
            dg = Datagram()
            dg.addUint16(msgType)
            dg.addUint32(objectId)
            di = DatagramIterator(dg)
            di.getUint16()
            self.assertTrue(cr._OTPClientRepository__recordObjectMessage(msgType, di))

        cr._OTPClientRepository__doGenerate = Mock(
            side_effect=lambda *args: cr.doId2do.__setitem__(args[0], object()))
        receiveGenerate()
        receiveMessage(CLIENT_OBJECT_SET_FIELD)
        receiveMessage(CLIENT_OBJECT_LEAVING)
        cr._OTPClientRepository__doId2pendingInterest[501] = 7
        receiveMessage(CLIENT_OBJECT_SET_FIELD, 501)

        cr._interests[7].pendingDelete = True
        cr._interests[8] = Interest(False, [])
        cr.handleMessageType = Mock()
        receiveGenerate()

        pending = cr._OTPClientRepository__pendingMessages[7]
        self.assertEqual(len(pending), 1)
        self.assertEqual(DatagramIterator(pending[0]).getUint16(), CLIENT_OBJECT_SET_FIELD)
        self.assertEqual(cr._OTPClientRepository__doId2pendingInterest, {501: 7})
        self.assertIn(doId, cr.doId2do)

        cr.handleInterestDoneMessage = Mock()
        done = Datagram()
        done.addUint32(70)
        done.addUint16(7)
        cr.gotInterestDoneMessage(DatagramIterator(done))
        cr._OTPClientRepository__doGenerate.assert_called_once()
        cr.handleMessageType.assert_not_called()

    def test_stale_immediate_generates_keep_class_order(self):
        from panda3d.core import Datagram, DatagramIterator

        class Interest:
            parentId = 400
            zoneIdList = 12746
            events = []

            def isPendingDelete(self):
                return self.pendingDelete

        old = Interest()
        old.pendingDelete = True
        replacement = Interest()
        replacement.pendingDelete = False
        generated = []
        cr = OTPClientRepository.__new__(OTPClientRepository)
        cr.deferredGenerates = []
        cr._interests = {7: old, 8: replacement}
        cr._OTPClientRepository__pendingGenerates = {7: [
            (502, 400, 12746, 3, Datagram(b'\0' * 16), False),
            (501, 400, 12746, 1, Datagram(b'\0' * 16), False),
        ]}
        cr._OTPClientRepository__pendingMessages = {}
        cr._OTPClientRepository__doId2pendingInterest = {501: 7, 502: 7}
        cr._OTPClientRepository__orphanGenerates = {}
        cr.doId2do = {}
        cr._OTPClientRepository__doGenerate = Mock(
            side_effect=lambda doId, *args: generated.append(doId))
        cr.handleInterestDoneMessage = Mock()

        dg = Datagram()
        dg.addUint32(70)
        dg.addUint16(7)
        cr.gotInterestDoneMessage(DatagramIterator(dg))

        self.assertEqual(generated, [501, 502])

    def test_reopened_interest_replaces_a_held_orphan_and_its_messages(self):
        from direct.distributed.MsgTypes import CLIENT_ENTER_OBJECT_REQUIRED, CLIENT_OBJECT_SET_FIELD
        from panda3d.core import Datagram, DatagramIterator

        class Interest:
            def __init__(self, pendingDelete, events):
                self.parentId = 400
                self.zoneIdList = 12746
                self.pendingDelete = pendingDelete
                self.events = events

            def isPendingDelete(self):
                return self.pendingDelete

        cr = OTPClientRepository.__new__(OTPClientRepository)
        cr.deferredGenerates = []
        cr._interests = {7: Interest(True, ['old']), 8: Interest(False, [])}
        cr._OTPClientRepository__pendingGenerates = {7: [
            (500, 400, 12746, 1, Datagram(b'\0' * 16), False)]}
        cr._OTPClientRepository__pendingMessages = {7: []}
        cr._OTPClientRepository__doId2pendingInterest = {500: 7}
        cr._OTPClientRepository__orphanGenerates = {}
        cr.doId2do = {}
        held = [False]

        def generate(doId, *args):
            if not held[0]:
                held[0] = True
                cr._OTPClientRepository__orphanGenerates[doId] = (400, 12746, 1, Datagram(), 0, False)
                cr._OTPClientRepository__doId2pendingInterest[doId] = ('orphan', doId)

        cr._OTPClientRepository__doGenerate = Mock(side_effect=generate)
        cr.handleInterestDoneMessage = Mock()

        update = Datagram()
        update.addUint16(CLIENT_OBJECT_SET_FIELD)
        update.addUint32(500)
        cr._OTPClientRepository__pendingMessages[7].append(update)
        done = Datagram()
        done.addUint32(70)
        done.addUint16(7)
        cr.gotInterestDoneMessage(DatagramIterator(done))

        self.assertEqual(cr._OTPClientRepository__pendingMessages[('orphan', 500)], [update])

        fresh = Datagram()
        fresh.addUint16(CLIENT_ENTER_OBJECT_REQUIRED)
        fresh.addUint32(500)
        fresh.addUint32(400)
        fresh.addUint32(12746)
        fresh.addUint16(1)
        di = DatagramIterator(fresh)
        di.getUint16()
        cr.handleGenerateWithRequired(di)

        self.assertNotIn(500, cr._OTPClientRepository__orphanGenerates)
        self.assertNotIn(('orphan', 500), cr._OTPClientRepository__pendingMessages)
        self.assertNotIn(500, cr._OTPClientRepository__doId2pendingInterest)


@unittest.skipIf(OTPClientRepository is None, 'OTPClientRepository needs libotp')
class OrphanGenerateTests(unittest.TestCase):
    # The client agent sends the parts of a ship after acknowledging that we removed
    # the interest in them, if the interest was still opening. They must wait for
    # their ship, it won't send them again.

    ShipId, SailId, MastId = 100000157, 401000001, 100000158
    ShipClass, PartClass = 1, 2

    def setUp(self):
        class Part:
            requiresParentObj = True

        self.generated = []
        cr = self.cr = OTPClientRepository.__new__(OTPClientRepository)
        cr._interests = {}
        cr.doId2do = {}
        cr.handler = None
        cr._OTPClientRepository__pendingGenerates = {}
        cr._OTPClientRepository__pendingMessages = {}
        cr._OTPClientRepository__doId2pendingInterest = {}
        cr._OTPClientRepository__orphanGenerates = {}
        cr.dclassesByNumber = {
            classId: Mock(getClassDef=Mock(return_value=classDef))
            for classId, classDef in ((self.ShipClass, object), (self.PartClass, Part))}

        def generate(dclass, doId, di, parentId, zoneId):
            self.generated.append((doId, di.getString()))
            cr.doId2do[doId] = object()

        cr.generateWithRequiredFields = generate
        cr.handleUpdateField = Mock(side_effect=lambda di: self.generated.append(('update', di.getUint32())))
        cr.handleDisable = Mock()

    def receiveGenerate(self, doId, parentId, classId, data):
        from panda3d.core import Datagram, DatagramIterator
        dg = Datagram()
        dg.addUint16(142)  # CLIENT_ENTER_OBJECT_REQUIRED
        for value in (doId, parentId, 2):
            dg.addUint32(value)
        dg.addUint16(classId)
        dg.addString(data)
        di = DatagramIterator(dg)
        di.getUint16()
        self.cr.handleGenerateWithRequired(di)

    def receiveMessage(self, msgType, doId):
        from panda3d.core import Datagram, DatagramIterator
        dg = Datagram()
        dg.addUint16(msgType)
        dg.addUint32(doId)
        di = DatagramIterator(dg)
        di.getUint16()
        self.cr.handleMessageType(msgType, di)

    def receiveShip(self):
        self.receiveGenerate(self.ShipId, 1000, self.ShipClass, 'ship')

    def test_part_waits_for_its_ship(self):
        from otp.distributed.MsgTypes import CLIENT_OBJECT_SET_FIELD
        self.receiveGenerate(self.SailId, self.ShipId, self.PartClass, 'sail')
        self.receiveMessage(CLIENT_OBJECT_SET_FIELD, self.SailId)
        self.assertEqual(self.generated, [])

        self.receiveShip()
        self.assertEqual(self.generated, [
            (self.ShipId, 'ship'), (self.SailId, 'sail'), ('update', self.SailId)])
        self.assertEqual(self.cr._OTPClientRepository__orphanGenerates, {})
        self.assertEqual(self.cr._OTPClientRepository__doId2pendingInterest, {})
        self.assertEqual(self.cr._OTPClientRepository__pendingMessages, {})

    def test_part_of_a_present_ship_is_generated_at_once(self):
        self.receiveShip()
        self.receiveGenerate(self.SailId, self.ShipId, self.PartClass, 'sail')
        self.assertEqual(self.generated[1], (self.SailId, 'sail'))

    def test_part_that_leaves_first_is_never_generated(self):
        from otp.distributed.MsgTypes import CLIENT_OBJECT_LEAVING
        self.receiveGenerate(self.SailId, self.ShipId, self.PartClass, 'sail')
        self.receiveGenerate(self.MastId, self.ShipId, self.PartClass, 'mast')
        self.receiveMessage(CLIENT_OBJECT_LEAVING, self.SailId)
        self.cr.handleDisable.assert_not_called()

        self.receiveShip()
        self.assertEqual(self.generated, [(self.ShipId, 'ship'), (self.MastId, 'mast')])

    def test_part_sent_again_replaces_the_held_one(self):
        self.receiveGenerate(self.SailId, self.ShipId, self.PartClass, 'old')
        self.cr.doId2do[self.ShipId] = object()
        self.receiveGenerate(self.SailId, self.ShipId, self.PartClass, 'new')
        self.assertEqual(self.generated, [(self.SailId, 'new')])
        self.assertEqual(self.cr._OTPClientRepository__orphanGenerates, {})

    def test_leaving_the_shard_forgets_held_parts(self):
        self.receiveGenerate(self.SailId, self.ShipId, self.PartClass, 'sail')
        self.cr.clearOrphanGenerates()
        self.receiveShip()
        self.assertEqual(self.generated, [(self.ShipId, 'ship')])


@unittest.skipIf(OTPClientRepository is None, 'OTPClientRepository needs libotp')
class GuildLogoutTests(unittest.TestCase):
    # GuildManagerUD sends guild updates directly to avatar channels and never
    # opens AIInterestHandles.PIRATES_GUILD; asking Astron to remove it on
    # logout ejects the client.

    def test_guild_manager_logout_does_not_remove_unopened_ai_interest(self):
        from otp.friends.GuildManager import GuildManager

        gm = GuildManager.__new__(GuildManager)
        gm.cr = Mock()
        gm.handleLogout()
        gm.cr.removeAIInterest.assert_not_called()


if __name__ == '__main__':
    unittest.main()
