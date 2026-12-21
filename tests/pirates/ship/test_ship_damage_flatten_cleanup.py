from pirates.shipparts.TextureFlattenManager import TextureFlattenManager


def test_clearing_deleted_hull_panels_preserves_other_damage():
    manager = TextureFlattenManager.__new__(TextureFlattenManager)
    deleted = object()
    active = object()
    manager.splattableObjects = {(deleted, 0): 2, (active, 0): 3, (deleted, 1): 1}

    manager.clearSplattables(deleted)

    assert manager.splattableObjects == {(active, 0): 3}
