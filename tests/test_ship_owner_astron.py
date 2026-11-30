import struct
import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch

from tests import test_astron_chat_relay as harness
from tests.pirates.ship.test_ship_ai import loader_ud
from otp.distributed.MsgTypes import (STATESERVER_OBJECT_DELETE_RAM, STATESERVER_OBJECT_GET_LOCATION,
    STATESERVER_OBJECT_GET_LOCATION_RESP, STATESERVER_OBJECT_SET_LOCATION)
from pirates.ship.DistributedShipAI import DistributedShipAI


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

    def test_owner_reconnect_regenerates_owner_view_of_ship_still_in_ram(self):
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
            sendActivate=Mock(), shipLoader=Mock(),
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

    def test_put_away_ship_still_reports_its_deletion_to_the_ai(self):
        cluster = self.cluster
        oceanId, shipId, cannonId = 3100, 3101, 3102
        root = cluster.dcFile.getClassByName('Root').getNumber()
        cluster.md.sendTo(harness.StateServer, harness.STATESERVER_CREATE_OBJECT_WITH_REQUIRED,
            struct.pack('<IIIH', oceanId, 0, 0, root))
        cluster.md.sendTo(oceanId, harness.STATESERVER_OBJECT_SET_AI, struct.pack('<Q', harness.AIChannel))
        cluster.md.sendTo(harness.StateServer, harness.STATESERVER_CREATE_OBJECT_WITH_REQUIRED,
            struct.pack('<IIIH', shipId, oceanId, 2331, root))
        cluster.md.sendTo(harness.StateServer, harness.STATESERVER_CREATE_OBJECT_WITH_REQUIRED,
            struct.pack('<IIIH', cannonId, shipId, 8003, root))
        cluster.md.receive()

        # The last crew member leaves, so the AI puts the ship away:
        ship = SimpleNamespace(doId=shipId, parentId=oceanId, crew=[42], clientControllerDoId=0,
            PutAwayWhenEmpty=True, ignore=Mock(), air=SimpleNamespace(worldGridManager=Mock()),
            getParentObj=lambda: None, b_setGameState=Mock(), b_setDeploy=Mock(),
            b_setLocation=lambda parentId, zoneId: cluster.md.sendTo(
                shipId, STATESERVER_OBJECT_SET_LOCATION, struct.pack('<II', parentId, zoneId)))
        ship.removeCrewMember = lambda avatar: ship.crew.remove(avatar.doId)
        avatar = SimpleNamespace(doId=42, getDeleteEvent=lambda: 'delete-42',
            b_setShipId=Mock(), b_setActiveShipId=Mock(), b_setCrewShipId=Mock())
        with patch('pirates.ship.DistributedShipAI.DistributedPlayerPirateAI', SimpleNamespace):
            DistributedShipAI._playerDeparted(ship, avatar)
        cluster.md.receive()

        # The owner then logs out and the UberDOG unloads the ship. The AI must hear
        # about it, otherwise a stale ship without cannons or wheel is redeployed:
        cluster.md.sendTo(shipId, STATESERVER_OBJECT_DELETE_RAM, struct.pack('<I', shipId))
        deleted = set()
        for message in cluster.md.receive():
            offset = 1 + 8 * message[0]
            msgType, = struct.unpack('<H', message[offset + 8:offset + 10])
            if msgType == STATESERVER_OBJECT_DELETE_RAM:
                deleted.add(struct.unpack('<I', message[offset + 10:offset + 14])[0])
        self.assertIn(shipId, deleted)
        self.assertIn(cannonId, deleted)


if __name__ == '__main__':
    unittest.main()
