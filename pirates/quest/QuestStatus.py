from direct.directnotify import DirectNotifyGlobal
from pirates.quest import QuestLadderDB
from pirates.uberdog import DistributedInventoryBase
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

    def assignQuest(self, quest, populateHistory = False):
        questId = quest.getQuestId()
        for (ladderId, ladderDNA) in list(QuestLadderDB.FameQuestLadderDict.items()):
            if ladderDNA.hasQuest(questId):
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

    def pruneInactiveLadders(self, activeQuestIds = None, removedQuest = None):
        # On the client, dropped or completed quests are removed from inventory
        # without firing the AI-only dropped event, leaving stale ladders in
        # self.ladders that block DistributedQuestGiver.hasQuestOffers until relog.
        if removedQuest is not None:
            removedQuestId = removedQuest.getQuestId()
            questStub = self.getQuestStub(removedQuestId)
            if questStub and questStub.quest is removedQuest:
                questStub.unlinkQuest(removedQuestId)

        if activeQuestIds is None:
            quests = self.getCurrentQuests() or []
            activeQuestIds = [q.getQuestId() for q in quests if q is not removedQuest]

        for ladderName, ladder in list(self.ladders.items()):
            if not any(ladder.hasQuest(questId) for questId in activeQuestIds):
                self.deleteLadder(ladderName)

    def handleLadderComplete(self, ladder):
        ladderName = ladder.getName()
        if ladderName not in self.ladders:
            self.notify.warning('%s not in ladders dict!' % ladderName)
            ladder.destroy()
        else:
            self.ladderDeleteList.append(ladderName)

    def deleteLadder(self, ladderName):
        if ladderName in self.ladders:
            self.ladders[ladderName].destroy()
            del self.ladders[ladderName]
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
