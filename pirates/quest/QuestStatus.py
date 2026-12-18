from direct.directnotify import DirectNotifyGlobal
from pirates.quest import QuestLadderDB
from pirates.uberdog import DistributedInventoryBase
from pirates.uberdog.UberDogGlobals import InventoryCategory
from pirates.piratesbase.PLocalizer import NPCNames

class QuestStatus:
    notify = DirectNotifyGlobal.directNotify.newCategory('QuestStatus')

    def __init__(self, av):
        self.av = av
        self.ladders = {}
        self.choiceContainers = {}
        self.invRequest = DistributedInventoryBase.DistributedInventoryBase.getInventory(self.av.inventoryId, self.createLadders)
        self.NPCInteractMode = False
        self.cacheHistoryMode = False
        self.ladderDeleteList = []
        self.questDoId2QuestId = {}
        self.pendingPruneLadders = set()
        self.initialized = False

    def delete(self):

        try:
            self.QuestStatus_deleted
        except:
            self.QuestStatus_deleted = 1
            self.choiceContainers = {}
            for ladder in list(self.ladders.values()):
                ladder.destroy()

            self.ladders = {}
            self.ladderDeleteList = []
            self.questDoId2QuestId = {}
            self.pendingPruneLadders = set()
            self.av = None
            DistributedInventoryBase.DistributedInventoryBase.cancelGetInventory(self.invRequest)

    def forceInit(self):
        if not self.initialized:
            inv = localAvatar.getInventory()
            if inv:
                self.createLadders(inv)
                self.initialized = True
            else:
                self.notify.warning('inventory not available yet!')

    def createLadders(self, inventory):
        if inventory:
            for quest in inventory.getQuestList():
                self.assignQuest(quest)

            ladderChoiceContainers = []
            for ladder in list(self.ladders.values()):
                ladder.getChoiceContainers(ladderChoiceContainers)

            choiceInts = self.av.getCurrentQuestChoiceContainers()
            for container in ladderChoiceContainers:
                containerInt = container.getQuestInt()
                if containerInt in choiceInts:
                    self.choiceContainers[container.getName()] = container

    def _getQuestDoId2QuestId(self):
        questMap = getattr(self, 'questDoId2QuestId', None)
        if questMap is None:
            questMap = {}
            self.questDoId2QuestId = questMap
        return questMap

    def _getPendingPruneLadders(self):
        pending = getattr(self, 'pendingPruneLadders', None)
        if pending is None:
            pending = set()
            self.pendingPruneLadders = pending
        return pending

    def assignQuest(self, quest, populateHistory = False):
        questId = quest.getQuestId()
        questDoId = getattr(quest, 'doId', None)
        if questDoId:
            self._getQuestDoId2QuestId()[questDoId] = questId

        pendingPrune = self._getPendingPruneLadders()
        for (ladderId, ladderDNA) in list(QuestLadderDB.FameQuestLadderDict.items()):
            if ladderDNA.hasQuest(questId):
                pendingPrune.discard(ladderId)
                if ladderId not in self.ladders:
                    self.ladders[ladderId] = ladderDNA.constructDynamicCopy(self.av)

                ladder = self.ladders[ladderId]
                if ladder.linkQuest(quest):
                    if populateHistory:
                        questStub = ladder.getQuestStub(questId)
                        self.cacheHistoryMode = True
                        questStub.completePreviousContainers()
                        self.cacheHistoryMode = False

        for (ladderId, ladderDNA) in list(QuestLadderDB.FortuneQuestLadderDict.items()):
            if ladderDNA.hasQuest(questId):
                pendingPrune.discard(ladderId)
                if ladderId not in self.ladders:
                    self.ladders[ladderId] = ladderDNA.constructDynamicCopy(self.av)

                ladder = self.ladders[ladderId]
                if ladder.linkQuest(quest):
                    if populateHistory:
                        questStub = ladder.getQuestStub(questId)
                        self.cacheHistoryMode = True
                        questStub.completePreviousContainers()
                        self.cacheHistoryMode = False

        if populateHistory:
            self.writeHistory()

    def handleQuestDropped(self, droppedQuest, ladder):
        quests = self.getCurrentQuests() or []
        ladderActive = False
        droppedQuestId = droppedQuest.getQuestId()
        for quest in quests:
            questId = quest.getQuestId()
            if questId != droppedQuestId and ladder.hasQuest(questId):
                ladderActive = True
                break

        if not ladderActive:
            ladderName = ladder.getName()
            if ladderName in QuestLadderDB.FortuneQuestLadderDict:
                ladder.destroy()
                if ladderName in self.ladders:
                    del self.ladders[ladderName]
                else:
                    self.notify.warning('%s not in ladders dict!' % ladderName)
            elif ladderName in QuestLadderDB.FameQuestLadderDict:
                self.notify.warning('%s: final quest dropped!' % ladderName)
            else:
                self.notify.warning('%s not in fame or fortune dict!' % ladderName)

    def handleInventoryQuestRemoved(self, questDoId, removedQuest = None):
        # On the client, confirmed quest removal from inventory does not fire
        # the AI-only dropped event. Unlink the removed quest and prune only
        # the affected ladder once all remaining inventory quest doIds have
        # generated, so late-arriving follow-up quests are not treated as gone.
        removedQuestId = self._getQuestDoId2QuestId().pop(questDoId, None)
        if removedQuestId is None and removedQuest is not None:
            removedQuestId = removedQuest.getQuestId()
        if removedQuestId is None:
            cr = getattr(self.av, 'cr', None)
            if cr is not None:
                distQuest = cr.doId2do.get(questDoId)
                if distQuest is not None and hasattr(distQuest, 'getQuestId'):
                    removedQuest = distQuest
                    removedQuestId = distQuest.getQuestId()

        if removedQuestId is None:
            return

        questStub = self.getQuestStub(removedQuestId)
        if questStub and questStub.quest is not None:
            if (removedQuest is questStub.quest or
                    getattr(questStub.quest, 'doId', None) == questDoId):
                questStub.unlinkQuest(removedQuestId)

        pendingPrune = self._getPendingPruneLadders()
        for ladderName, ladder in list(self.ladders.items()):
            if ladder.hasQuest(removedQuestId):
                pendingPrune.add(ladderName)

        self._prunePendingLadders(excludedDoId = questDoId)

    def handleInventoryQuestAdded(self, quest):
        if quest is not None:
            self.assignQuest(quest)
        if self._getPendingPruneLadders():
            self._prunePendingLadders()

    def _prunePendingLadders(self, excludedDoId = None):
        pendingPrune = self._getPendingPruneLadders()
        if not pendingPrune:
            return

        inventory = self.av.getInventory()
        if not inventory:
            return

        generatedQuests = [q for q in inventory.getQuestList()
                           if getattr(q, 'doId', None) != excludedDoId]
        if hasattr(inventory, 'getDoIdListCategory'):
            remainingDoIds = [doId for doId in inventory.getDoIdListCategory(InventoryCategory.QUESTS)
                              if doId != excludedDoId]
            generatedDoIds = {getattr(q, 'doId', None) for q in generatedQuests}
            if any(doId not in generatedDoIds for doId in remainingDoIds):
                return

        activeQuestIds = [q.getQuestId() for q in generatedQuests]
        for ladderName in list(pendingPrune):
            ladder = self.ladders.get(ladderName)
            if ladder is None:
                pendingPrune.discard(ladderName)
                continue
            if not any(ladder.hasQuest(questId) for questId in activeQuestIds):
                self.deleteLadder(ladderName)
            pendingPrune.discard(ladderName)

    def handleLadderComplete(self, ladder):
        ladderName = ladder.getName()
        if ladderName not in self.ladders:
            self.notify.warning('%s not in ladders dict!' % ladderName)
            ladder.destroy()
        else:
            self.ladderDeleteList.append(ladderName)

    def deleteLadder(self, ladderName):
        if ladderName in self.ladders:
            ladder = self.ladders[ladderName]
            ladderChoiceContainers = []
            ladder.getChoiceContainers(ladderChoiceContainers)
            for container in ladderChoiceContainers:
                name = container.getName()
                if self.choiceContainers.get(name) is container:
                    del self.choiceContainers[name]
            ladder.destroy()
            del self.ladders[ladderName]
            self._getPendingPruneLadders().discard(ladderName)
        else:
            self.notify.warning('%s not in ladders dict!' % ladderName)

    def getCurrentQuests(self):
        inventory = self.av.getInventory()
        if not inventory:
            self.notify.warning('av: %s has no inventory!' % self.av.getDoId())
            return None

        quests = inventory.getQuestList()
        if len(quests) == 0:
            self.notify.warning('av: %s has no active quests!' % self.av.getDoId())
            return None

        return quests

    def getCurrentQuest(self, questId):
        quests = self.getCurrentQuests()
        for q in quests:
            if q.questId == questId:
                return q
        return None

    def addCurrentQuestChoiceContainer(self, container):
        nameInt = container.getQuestInt()
        containers = self.av.getCurrentQuestChoiceContainers()
        if nameInt in containers:
            self.notify.warning('%d already in choice container list!' % nameInt)
            return

        containers.append(nameInt)
        if self.cacheHistoryMode == False:
            self.av.b_setCurrentQuestChoiceContainers(containers)
        else:
            self.av.setCurrentQuestChoiceContainers(containers)
        self.choiceContainers[container.getName()] = container

    def removeCurrentQuestChoiceContainer(self, container):
        nameInt = container.getQuestInt()
        containers = self.av.getCurrentQuestChoiceContainers()
        if nameInt in containers:
            containers.remove(nameInt)

        if self.cacheHistoryMode == False:
            self.av.b_setCurrentQuestChoiceContainers(containers)
        else:
            self.av.setCurrentQuestChoiceContainers(containers)
        name = container.getName()
        if name in self.choiceContainers:
            del self.choiceContainers[name]

    def clearHistory(self):
        ladderHistory = self.av.getQuestLadderHistory()
        if len(ladderHistory):
            self.av.b_setQuestLadderHistory([])

    def writeHistory(self):
        ladderHistory = self.av.getQuestLadderHistory()
        self.av.b_setQuestLadderHistory(ladderHistory)
        choiceContainers = self.av.getCurrentQuestChoiceContainers()
        self.av.b_setCurrentQuestChoiceContainers(choiceContainers)

    def removeFromHistory(self, ladder):
        ladderHistory = self.av.getQuestLadderHistory()
        ladderInt = ladder.getQuestInt()
        if ladderInt in ladderHistory:
            ladderHistory.remove(ladderInt)

        self.av.setQuestLadderHistory(ladderHistory)

    def updateHistory(self, completedContainer):
        if completedContainer.isChoice():
            self.removeCurrentQuestChoiceContainer(completedContainer)

        ladderHistory = self.av.getQuestLadderHistory()
        downstreamContainers = []
        completedContainer.getDownstreamContainers(downstreamContainers)
        for container in downstreamContainers:
            questInt = container.getQuestInt()
            self.notify.debug('QuestInt in question: %s' % questInt)
            if questInt in ladderHistory:
                self.notify.warning('For avatar: %s; Purging child questInt: %s' % (self.av.doId, questInt))
                ladderHistory.remove(questInt)

        newQuestInt = completedContainer.getQuestInt()
        if newQuestInt not in ladderHistory:
            ladderHistory.append(newQuestInt)
        else:
            self.notify.warning('%d already in ladder history' % newQuestInt)
        if self.cacheHistoryMode == False:
            self.av.b_setQuestLadderHistory(ladderHistory)
        else:
            self.av.setQuestLadderHistory(ladderHistory)

    def __getDeepestChoiceContainerWithGiver(self, giverId):
        deepestContainer = None
        for container in list(self.choiceContainers.values()):
            if giverId == container.getGiverId():
                deepestContainer = container

        return deepestContainer

    def getQuestOffersFromGiver(self, giverId):
        quests = self.getCurrentQuests()
        if not quests:
            return (None, None, 0)

        container = self.__getDeepestChoiceContainerWithGiver(giverId)
        if not container:
            return (None, None, 0)

        offers = container.getValidContainers()
        finalOffers = []
        completedLadders = self.av.getQuestLadderHistory()
        for offer in offers:
            if offer.getQuestInt() not in completedLadders:
                finalOffers = [offer] + finalOffers

        totalOffers = container.getContainers()
        numIncomplete = 0
        for offer in totalOffers:
            if offer.getQuestInt() not in completedLadders:
                numIncomplete = numIncomplete + 1

        numAssignedIncomplete = numIncomplete - len(finalOffers)
        if len(finalOffers) == 0:
            pass

        return (finalOffers, container, numAssignedIncomplete)

    def hasLadderQuest(self, quest):
        return self.hasLadderQuestId(quest.getQuestId())

    def hasLadderQuestId(self, questId):
        for currLadder in list(self.ladders.values()):
            if currLadder.hasQuest(questId):
                return True

        return False

    def getContainer(self, name):
        for ladder in list(self.ladders.values()):
            ctr = ladder.getContainer(name)
            if ctr:
                return ctr
        return None

    def getLadderIdWithQuestId(self, questId):
        for ladder in list(self.ladders.values()):
            if ladder.hasQuest(questId):
                return ladder.getName()
        return None

    def hasQuestIdLadderId(self, questId, ladderId):
        ladder = self.ladders.get(ladderId)
        if ladder:
            return ladder.hasQuest(questId)
        else:
            self.notify.warning('%s not in ladder list!' % ladderId)
            return False

    def getQuestStub(self, questId):
        for currLadder in list(self.ladders.values()):
            stub = currLadder.getQuestStub(questId)
            if stub:
                return stub
        return None

    def getNextQuestId(self, questId):
        for currLadder in list(self.ladders.values()):
            if currLadder.hasQuest(questId):
                return currLadder.getNextQuestId(questId)
        return None

    def getSiblingQuestIds(self, questId):
        for currLadder in list(self.ladders.values()):
            if currLadder.hasQuest(questId):
                return currLadder.getSiblingQuestIds(questId)

        return []

    def getCompletedContainer(self, questId, completedStubCount):
        ladderHistory = self.av.getQuestLadderHistory()
        for containerInt in ladderHistory:
            for ladder in list(self.ladders.values()):
                container = ladder.getContainerInt(containerInt)
                if container:
                    includeSelf = True
                    if completedStubCount > 1:
                        if questId == container.getName():
                            self.notify.debug('getCompletedContainer().questId Excluded: %s' % questId)
                            self.notify.debug('getCompletedContainer().completedStubCount: %s' % completedStubCount)
                            includeSelf = False

                    if container and container.hasQuest(questId) and includeSelf:
                        ladderName = ladder.getName()
                        if ladderName in self.ladderDeleteList:
                            self.deleteLadder(ladderName)
                            self.ladderDeleteList.remove(ladderName)

                        self.notify.debug('getCompletedContainer().container.getName() Returned: %s' % container.getName())
                        return container
        return None

    def dropSameLadderQuests(self, questId):
        droppedQuests = []
        for (ladderId, ladderDNA) in list(QuestLadderDB.FameQuestLadderDict.items()):
            if ladderDNA.hasQuest(questId):
                currQuests = self.av.getInventory().getQuestList()
                for quest in currQuests:
                    if ladderDNA.hasQuest(quest.getQuestId()):
                        droppedQuests.append(quest.getDeletedEventString())
                        base.air.questMgr.dropQuest(self.av, quest)

        for (ladderId, ladderDNA) in list(QuestLadderDB.FortuneQuestLadderDict.items()):
            if ladderDNA.hasQuest(questId):
                currQuests = self.av.getInventory().getQuestList()
                for quest in currQuests:
                    if ladderDNA.hasQuest(quest.getQuestId()):
                        droppedQuests.append(quest.getDeletedEventString())
                        base.air.questMgr.dropQuest(self.av, quest)

        return droppedQuests

    def setNPCInteractMode(self, mode):
        self.NPCInteractMode = mode

    def getNPCInteractMode(self):
        return self.NPCInteractMode

    def getFortuneOffers(self, giverId):
        offers = []
        for ladder in list(QuestLadderDB.FortuneQuestLadderDict.values()):
            if giverId == ladder.getGiverId():
                offers.append(ladder)

        return offers
