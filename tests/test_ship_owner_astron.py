import struct
import unittest
from types import SimpleNamespace
from unittest.mock import Mock

from tests import test_astron_chat_relay as harness
from tests.pirates.ship.test_ship_ai import loader_ud
from otp.distributed.MsgTypes import STATESERVER_OBJECT_GET_LOCATION, STATESERVER_OBJECT_GET_LOCATION_RESP


@unittest.skipUnless(harness.findAstrond(), 'astrond is not available')
class ShipOwnerAstronTests(unittest.TestCase):

    @classmethod
    def setUpClass(cls):
        cls.cluster = harness.AstronChatRelayTests
        cls.cluster.setUpClass()

    @classmethod
    def tearDownClass(cls):
        cls.cluster.tearDownClass()

    def getLocation(self, doId):
        self.cluster.md.sendTo(doId, STATESERVER_OBJECT_GET_LOCATION, struct.pack('<I', 70))
        for message in self.cluster.md.receive():
            offset = 1 + 8 * message[0]
            msgType, = struct.unpack('<H', message[offset + 8:offset + 10])
            if msgType == STATESERVER_OBJECT_GET_LOCATION_RESP:
                context, objectId, parentId, zoneId = struct.unpack('<IIII', message[offset + 10:])
                self.assertEqual((context, objectId), (70, doId))
                return parentId, zoneId
        self.fail('Ship no longer exists on the State Server')

    def test_owner_reconnect_refreshes_inventory_without_removing_ship_from_crew(self):
        cluster = self.cluster
        shipId = 3001
        channel = cluster.listenerChannel
        cluster.md.sendTo(harness.StateServer, harness.STATESERVER_CREATE_OBJECT_WITH_REQUIRED,
            struct.pack('<IIIH', shipId, harness.ParentId, harness.ZoneId, cluster.player.getNumber())
            + harness.packString('Ship'))
        cluster.md.sendTo(shipId, harness.STATESERVER_OBJECT_SET_OWNER, struct.pack('<Q', channel))
        generated = cluster.listener.receive()
        self.assertIn((172, shipId), [
            struct.unpack('<HI', message[:6]) for message in generated if len(message) >= 6])
        cluster.chatter.receive()

        # Setting the same owner is a no-op in Astron, so an ordinary activation
        # cannot restore an owner view missing after reconnect.
        cluster.md.sendTo(shipId, harness.STATESERVER_OBJECT_SET_OWNER, struct.pack('<Q', channel))
        self.assertNotIn(172, [struct.unpack('<H', message[:2])[0]
            for message in cluster.listener.receive()])

        air = SimpleNamespace(ourChannel=harness.AIChannel, dbId=1,
            dclassesByName={'DistributedInventoryUD': object()}, dbInterface=Mock(),
            getActivated=lambda doId, callback: callback(doId, True),
            sendActivate=Mock(),
            setOwner=lambda doId, owner: cluster.md.sendTo(
                doId, harness.STATESERVER_OBJECT_SET_OWNER, struct.pack('<Q', owner)),
            send=lambda datagram: cluster.md.send(bytes(datagram.getMessage())))
        fsm = loader_ud.ActivateShipFSM.__new__(loader_ud.ActivateShipFSM)
        fsm.air = air
        fsm.shipId = shipId
        fsm.inventoryId = 3002
        fsm.accountId = channel >> 32
        fsm.avatarId = channel & 0xFFFFFFFF
        fsm._shipInventoryActivatedCallback(fsm.inventoryId)

        air.sendActivate.assert_not_called()
        regenerated = cluster.listener.receive()
        self.assertIn((172, shipId), [
            struct.unpack('<HI', message[:6]) for message in regenerated if len(message) >= 6])
        self.assertEqual(self.getLocation(shipId), (harness.ParentId, harness.ZoneId))
        cluster.listener.close()
        remainingCrewMessages = cluster.chatter.receive()
        self.assertNotIn((132, shipId), [
            struct.unpack('<HI', message[:6]) for message in remainingCrewMessages if len(message) >= 6])
        self.assertEqual(self.getLocation(shipId), (harness.ParentId, harness.ZoneId))


if __name__ == '__main__':
    unittest.main()
