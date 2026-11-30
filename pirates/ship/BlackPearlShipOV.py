from direct.directnotify import DirectNotifyGlobal
from direct.distributed import DistributedObjectOV


class BlackPearlShipOV(DistributedObjectOV.DistributedObjectOV):
    # the AI makes whoever is at the Pearl's wheel it's owner, so the helmsman's client
    # may move it from cell to cell. The Pearl isn't the pilot's own ship, so unlike
    # PlayerShipOV this must not become the avatar's active ship...
    notify = DirectNotifyGlobal.directNotify.newCategory('BlackPearlShipOV')
