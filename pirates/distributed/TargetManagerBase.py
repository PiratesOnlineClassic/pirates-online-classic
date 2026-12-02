from direct.showbase.DirectObject import DirectObject


class TargetManagerBase:
    
    def __init__(self):
        self.objectDict = {}

    def delete(self):
        del self.objectDict

    def getUniqueId(self, obj):
        return obj.get_key()

    def addTarget(self, nodePathId, obj):
        self.objectDict[nodePathId] = obj

    def removeTarget(self, nodePathId):
        if nodePathId in self.objectDict:
            del self.objectDict[nodePathId]

    def getObjectFromNodepath(self, nodePath):
        return self.objectDict.get(nodePath.get_key(), None)


class TargetRegistrations(DirectObject):

    def __init__(self, cr, target):
        self.cr = cr
        self.target = target
        self.nodePathIds = {}
        # A separate listener cannot replace the avatar's own callback.
        self.accept('targetMgrCreated', self._managerCreated)

    def add(self, nodePathId):
        self.nodePathIds[nodePathId] = None
        targetMgr = getattr(self.cr, 'targetMgr', None)
        if targetMgr is not None:
            targetMgr.addTarget(nodePathId, self.target)

    def remove(self, nodePathId):
        self.nodePathIds.pop(nodePathId, None)
        targetMgr = getattr(self.cr, 'targetMgr', None)
        if targetMgr is not None:
            targetMgr.removeTarget(nodePathId)

    def destroy(self):
        self.ignoreAll()
        for nodePathId in list(self.nodePathIds):
            self.remove(nodePathId)
        self.cr = None
        self.target = None

    def _managerCreated(self):
        targetMgr = getattr(self.cr, 'targetMgr', None)
        if targetMgr is not None:
            for nodePathId in list(self.nodePathIds):
                targetMgr.addTarget(nodePathId, self.target)


