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
class RemoveAIInterestTests(unittest.TestCase):
    # GuildManager.handleLogout closes its AI interest on StopVisibilityEvent.
    # Astron requires a uint32 context before the uint16 handle in
    # CLIENT_REMOVE_INTEREST; omitting it makes the client agent eject with 109.

    def test_send_remove_ai_interest_includes_context_and_ai_bit(self):
        from direct.distributed.PyDatagramIterator import PyDatagramIterator
        from otp.ai import AIInterestHandles
        from otp.distributed.MsgTypes import CLIENT_REMOVE_INTEREST

        cr = OTPClientRepository.__new__(OTPClientRepository)
        sent = []
        cr.send = sent.append

        cr.removeAIInterest(AIInterestHandles.PIRATES_GUILD)

        self.assertEqual(len(sent), 1)
        di = PyDatagramIterator(sent[0])
        self.assertEqual(di.getUint16(), CLIENT_REMOVE_INTEREST)
        self.assertGreater(di.getUint32(), 0)
        self.assertEqual(di.getUint16(), (1 << 15) + AIInterestHandles.PIRATES_GUILD)
        self.assertEqual(di.getRemainingSize(), 0)

    def test_guild_manager_logout_does_not_remove_unopened_ai_interest(self):
        from otp.friends.GuildManager import GuildManager

        gm = GuildManager.__new__(GuildManager)
        gm.cr = Mock()
        gm.handleLogout()
        gm.cr.removeAIInterest.assert_not_called()


if __name__ == '__main__':
    unittest.main()
