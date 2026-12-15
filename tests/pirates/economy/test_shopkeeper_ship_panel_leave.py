import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch

from panda3d.core import loadPrcFile, loadPrcFileData

loadPrcFile('config/general.prc')
loadPrcFile('config/dev.prc')
loadPrcFileData('', 'audio-library-name null')

# real skill tables first (see test_band_ship_info_ai for why)
from pirates.battle import WeaponGlobals  # noqa: F401

from tests.pirates.ship.test_ship_ai import _TaskPatchedTestCase

from pirates.economy import DistributedShopKeeper as shopModule
from pirates.economy.DistributedShopKeeper import DistributedShopKeeper
from pirates.uberdog.DistributedInventoryBase import DistributedInventoryBase


class FinishShipSelectionTests(_TaskPatchedTestCase):
    """Leaving a ship submenu (Repair/Sell/Overhaul) destroys the panel
    and returns to the NPC's main interaction menu."""

    def makeKeeper(self, interactGUI):
        keeper = DistributedShopKeeper.__new__(DistributedShopKeeper)
        keeper.pickShipGUI = Mock()
        keeper.interactGUI = interactGUI
        keeper._DistributedShopKeeper__invRequest = None
        return keeper

    def test_leave_destroys_panel_and_reshows_interact_menu(self):
        interactGUI = Mock()
        keeper = self.makeKeeper(interactGUI)
        panel = keeper.pickShipGUI

        keeper.finishShipSelection()

        panel.destroy.assert_called_once_with()
        self.assertIsNone(keeper.pickShipGUI)
        interactGUI.show.assert_called_once_with()

    def test_leave_without_interact_gui_still_destroys_panel(self):
        keeper = self.makeKeeper(None)
        panel = keeper.pickShipGUI

        keeper.finishShipSelection()

        panel.destroy.assert_called_once_with()
        self.assertIsNone(keeper.pickShipGUI)

    def test_leave_cancels_pending_inventory_request(self):
        # startSellShip fetches the inventory asynchronously; leaving
        # before it arrives must cancel the request (as finishShopping
        # does), or the late callback adds ships to the destroyed panel...
        keeper = self.makeKeeper(Mock())
        keeper._DistributedShopKeeper__invRequest = 'req-1'

        with patch.object(DistributedInventoryBase, 'cancelGetInventory') as cancel:
            keeper.finishShipSelection()

        cancel.assert_called_once_with('req-1')
        self.assertIsNone(keeper._DistributedShopKeeper__invRequest)

    def test_leave_without_pending_request_does_not_cancel(self):
        keeper = self.makeKeeper(Mock())

        with patch.object(DistributedInventoryBase, 'cancelGetInventory') as cancel:
            keeper.finishShipSelection()

        cancel.assert_not_called()

    def test_reopened_submenu_leave_cancels_the_new_request(self):
        keeper = self.makeKeeper(Mock())
        firstPanel = keeper.pickShipGUI
        keeper._DistributedShopKeeper__invRequest = 'req-1'

        with patch.object(DistributedInventoryBase, 'cancelGetInventory') as cancel:
            keeper.finishShipSelection()

            # reopen a submenu: a fresh panel and a fresh request...
            keeper.pickShipGUI = Mock()
            secondPanel = keeper.pickShipGUI
            keeper._DistributedShopKeeper__invRequest = 'req-2'
            keeper.finishShipSelection()

        self.assertEqual([call.args for call in cancel.call_args_list],
            [('req-1',), ('req-2',)])
        firstPanel.destroy.assert_called_once_with()
        secondPanel.destroy.assert_called_once_with()
        self.assertIsNone(keeper.pickShipGUI)

    def test_leave_before_sell_inventory_arrives_unregisters_callback(self):
        # end to end with the real inventory registry: after leaving,
        # the arrival of the inventory can no longer dispatch the
        # sell panel's callback...
        keeper = self.makeKeeper(Mock())
        keeper.pickShipGUI = None
        panel = Mock()
        captured = {}

        def fakeGetInventory(inventoryId, callback):
            captured['callback'] = callback
            return 'req-7'

        fakeAvatar = SimpleNamespace(getInventoryId=lambda: 99)
        inventoryId = 99
        with patch.object(shopModule, 'ShipShoppingPanel', return_value=panel), \
                patch.object(shopModule, 'localAvatar', fakeAvatar, create=True), \
                patch.object(DistributedInventoryBase, 'getInventory', side_effect=fakeGetInventory):
            keeper.startSellShip(None)

        self.assertIs(keeper.pickShipGUI, panel)
        self.assertEqual(keeper._DistributedShopKeeper__invRequest, 'req-7')
        DistributedInventoryBase.GetInvRequestId2InvId['req-7'] = inventoryId
        DistributedInventoryBase.GetInvRequests[inventoryId] = {'req-7': captured['callback']}
        self.addCleanup(lambda: (
            DistributedInventoryBase.GetInvRequestId2InvId.pop('req-7', None),
            DistributedInventoryBase.GetInvRequests.pop(inventoryId, None)))

        keeper.finishShipSelection()

        panel.destroy.assert_called_once_with()
        self.assertIsNone(keeper._DistributedShopKeeper__invRequest)
        self.assertNotIn('req-7', DistributedInventoryBase.GetInvRequestId2InvId)
        self.assertNotIn(inventoryId, DistributedInventoryBase.GetInvRequests)


if __name__ == '__main__':
    unittest.main()
