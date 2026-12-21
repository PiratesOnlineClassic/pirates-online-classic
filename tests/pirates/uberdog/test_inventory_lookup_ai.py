from types import SimpleNamespace

from pirates.uberdog.DistributedInventoryManagerAI import DistributedInventoryManagerAI


class Inventory:
    def __init__(self, doId, ownerId):
        self.doId = doId
        self.ownerId = ownerId

    def getOwnerId(self):
        return self.ownerId

    def requestDelete(self):
        pass


def manager():
    mgr = DistributedInventoryManagerAI.__new__(DistributedInventoryManagerAI)
    mgr.inventories = {}
    mgr.inventoriesByOwner = {}
    mgr.inventoryOwnerIds = {}
    mgr.notify = SimpleNamespace(debug=lambda *args: None, exception=lambda *args: None)
    return mgr


def test_owner_index_and_registration_order():
    mgr = manager()
    first, second = Inventory(1, 10), Inventory(2, 10)
    mgr.addInventory(first)
    mgr.addInventory(second)
    assert mgr.getInventory(10) is first
    assert mgr.inventoriesByOwner == {10: [1, 2]}


def test_id_validation_mismatch_fallback_and_ship_owner():
    mgr = manager()
    ship, pirate = Inventory(1, 20), Inventory(2, 10)
    mgr.addInventory(ship)
    mgr.addInventory(pirate)
    assert mgr.getInventory(10) is pirate
    assert mgr.getInventoryById(1, ownerId=10) is pirate
    assert mgr.getInventoryById(1, ownerId=20) is ship


def test_owner_changes_duplicate_add_and_cleanup():
    mgr = manager()
    inv = Inventory(1, 10)
    mgr.addInventory(inv)
    mgr.addInventory(inv)
    inv.ownerId = 11
    mgr.updateInventoryOwner(inv, 10)
    assert mgr.inventoriesByOwner == {11: [1]}
    mgr.removeInventory(inv)
    assert mgr.inventoriesByOwner == {}
    assert mgr.inventoryOwnerIds == {}


def test_owner_change_before_registration():
    mgr = manager()
    inv = Inventory(1, 10)
    inv.ownerId = 11
    mgr.addInventory(inv)
    assert mgr.getInventory(11) is inv


def test_indexed_lookup_does_not_scan_other_inventories():
    mgr = manager()
    inv = Inventory(1, 10)
    mgr.addInventory(inv)
    mgr.inventories[2] = Inventory(2, 20)
    assert mgr.getInventory(10) is inv
