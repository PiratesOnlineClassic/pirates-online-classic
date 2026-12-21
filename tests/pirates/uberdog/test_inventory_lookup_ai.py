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


def test_duplicate_id_protection_and_identity_aware_removal():
    from pirates.uberdog.DistributedInventoryManagerAI import DistributedInventoryManagerAI
    from pirates.uberdog.DistributedInventoryAI import DistributedInventoryAI
    from types import SimpleNamespace

    air = SimpleNamespace(doId2do={}, dclassesByName={'DistributedInventoryManagerAI': None})
    mgr = DistributedInventoryManagerAI(air)

    class _AIInv(DistributedInventoryAI):
        def __init__(self, doId, ownerId):
            self.air = air
            self.doId = doId
            self.ownerId = ownerId
            self.deleted = False
        def requestDelete(self):
            self.deleted = True

    air.inventoryManager = mgr
    inv1 = _AIInv(500, 1001)
    dup = _AIInv(500, 1002)
    mgr.addInventory(inv1)
    mgr.addInventory(dup)
    # Duplicate doId must be ignored; original stays registered and indexed.
    assert mgr.inventories[500] is inv1
    assert mgr.getInventory(1001) is inv1
    assert mgr.getInventory(1002) is None

    # Identity-aware removal: stale/duplicate instance cannot remove inv1.
    mgr.removeInventory(dup)
    assert mgr.inventories[500] is inv1
    assert not inv1.deleted

    # Owner reassignment via AI-only setOwnerId preserves lookup precedence (earlier registration wins).
    inv2 = _AIInv(501, 1002)
    mgr.addInventory(inv2)
    inv1.setOwnerId(1002)
    assert mgr.getInventory(1001) is None
    assert mgr.getInventory(1002) is inv1

    mgr.removeInventory(inv1)
    assert mgr.getInventory(1002) is inv2
