from direct.gui.DirectGui import *
from direct.task import Task
from panda3d.core import *
from pirates.piratesgui import PiratesGuiGlobals
from pirates.piratesgui import InventoryPage
from pirates.piratesgui import WeaponPanel
from pirates.piratesgui.SkillButton import SkillButton
from pirates.piratesgui import InventoryItemGui
from pirates.piratesgui import InventoryItemList
from pirates.piratesbase import PiratesGlobals
from pirates.piratesbase import PLocalizer
from pirates.piratesgui.CombatTray import WeaponButton
from pirates.economy import EconomyGlobals
from pirates.economy.EconomyGlobals import *
from pirates.battle import WeaponGlobals
from pirates.reputation import ReputationGlobals

class WeaponPage(InventoryPage.InventoryPage):
    AmmoRanges = (
        (InventoryType.PistolRep, InventoryType.begin_WeaponPistolAmmo, InventoryType.end_WeaponPistolAmmo),
        (InventoryType.MusketRep, InventoryType.begin_WeaponMusketAmmo, InventoryType.end_WeaponMusketAmmo),
        (InventoryType.DaggerRep, InventoryType.begin_WeaponDaggerAmmo, InventoryType.end_WeaponDaggerAmmo),
        (InventoryType.GrenadeRep, InventoryType.begin_WeaponGrenadeAmmo, InventoryType.end_WeaponGrenadeAmmo),
        (InventoryType.CannonRep, InventoryType.begin_WeaponCannonAmmo, InventoryType.end_WeaponCannonAmmo))
    
    def __init__(self):
        InventoryPage.InventoryPage.__init__(self)
        self.initialiseoptions(WeaponPage)
        self.weaponPanels = {}
        self.tonicButtons = {}
        self.ammoOpen = False
        self.ammoInventoryId = None
        self.ammoEvents = []
        self.ammoRows = []
        self.inventoryReadyEvent = None
        self.ammoButton = DirectButton(
            parent=self, relief=DGG.GROOVE, frameColor=(0.26, 0.24, 0.21, 0.9),
            frameSize=(-0.16, 0.16, -0.035, 0.035),
            text=PLocalizer.AmmoInventoryTitle, text_fg=PiratesGuiGlobals.TextFG1,
            text_scale=0.03, pos=(0.88, 0, 1.31), command=self.openAmmo)
        self.ammoPanel = DirectFrame(
            parent=self, relief=DGG.GROOVE, frameColor=(0.16, 0.15, 0.13, 1),
            frameSize=(0, 1.08, 0, 1.38), sortOrder=10)
        self.ammoTitle = DirectLabel(
            parent=self.ammoPanel, relief=None, text=PLocalizer.AmmoInventoryTitle,
            text_fg=PiratesGuiGlobals.TextFG1, text_scale=0.05, pos=(0.54, 0, 1.29))
        self.ammoNote = DirectLabel(
            parent=self.ammoPanel, relief=None, text=PLocalizer.AmmoInventoryNote,
            text_fg=PiratesGuiGlobals.TextFG1, text_scale=0.023, pos=(0.54, 0, 1.22))
        self.ammoBackButton = DirectButton(
            parent=self.ammoPanel, relief=DGG.GROOVE, frameColor=(0.26, 0.24, 0.21, 0.9),
            frameSize=(-0.12, 0.12, -0.035, 0.035),
            text=PLocalizer.AmmoInventoryBack, text_fg=PiratesGuiGlobals.TextFG1,
            text_scale=0.03, pos=(0.54, 0, 0.06), command=self.closeAmmo)
        self.ammoList = DirectScrolledFrame(
            parent=self.ammoPanel, relief=None, state=DGG.NORMAL,
            manageScrollBars=1, autoHideScrollBars=1,
            frameSize=(0, 0.96, -0.98, 0), canvasSize=(0, 0.91, -0.98, 0),
            pos=(0.06, 0, 1.15))
        self.accept('press-wheel_up-%s' % self.ammoList.guiId, self.scrollAmmo, [-0.1])
        self.accept('press-wheel_down-%s' % self.ammoList.guiId, self.scrollAmmo, [0.1])
        self.ammoPanel.hide()

    def show(self):
        InventoryPage.InventoryPage.show(self)

    def hide(self):
        self.closeAmmo()
        self.equipStatus = 0
        InventoryPage.InventoryPage.hide(self)

    @staticmethod
    def getAmmoSkills():
        return [(skillId, WeaponGlobals.getSkillAmmoInventoryId(skillId))
                for skillId in WeaponGlobals.getAllAmmoSkills()
                if EconomyGlobals.getItemCategory(WeaponGlobals.getSkillAmmoInventoryId(skillId)) == ItemType.AMMO
                and not WeaponGlobals.isInfiniteAmmo(skillId)]

    @staticmethod
    def getAmmoStocks(inventory):
        stocks = {}
        for skillId, ammoId in WeaponPage.getAmmoSkills():
            quantity = inventory.getStackQuantity(ammoId)
            if quantity or inventory.getStackQuantity(skillId) > 1:
                repId = WeaponGlobals.getSkillReputationCategoryId(skillId)
                stocks[ammoId] = (repId, ammoId, quantity, inventory.getStackLimit(ammoId))
        for repId, begin, end in WeaponPage.AmmoRanges:
            for ammoId in range(begin, end):
                quantity = inventory.getStackQuantity(ammoId)
                if quantity:
                    stocks[ammoId] = (repId, ammoId, quantity, inventory.getStackLimit(ammoId))
        return sorted(stocks.values(), key=lambda row: (
            PLocalizer.InventoryTypeNames[row[0]], PLocalizer.InventoryTypeNames[row[1]]))

    def openAmmo(self):
        self.ammoOpen = True
        self.ammoPanel.show()
        self.refreshAmmo()
        inventory = localAvatar.getInventory()
        if inventory and not inventory.isReady():
            self.refreshList()

    def closeAmmo(self):
        self.ammoOpen = False
        self.ammoPanel.hide()
        for event in self.ammoEvents:
            self.ignore(event)
        self.ammoEvents = []
        self.ammoInventoryId = None

    def scrollAmmo(self, amount):
        if not self.ammoList.verticalScroll.isHidden():
            scroll = self.ammoList.verticalScroll
            scroll['value'] = max(0, min(1, scroll['value'] + amount))

    def refreshAmmo(self, *args, readyInventory=None):
        if not self.ammoOpen:
            return
        inventory = localAvatar.getInventory()
        inventoryId = inventory.getDoId() if inventory else None
        if inventoryId != self.ammoInventoryId:
            for event in self.ammoEvents:
                self.ignore(event)
            self.ammoEvents = []
            self.ammoInventoryId = inventoryId
            if inventoryId is not None:
                stackIds = set()
                for skillId, ammoId in self.getAmmoSkills():
                    stackIds.update((skillId, ammoId))
                for repId, begin, end in self.AmmoRanges:
                    stackIds.update(range(begin, end))
                self.ammoEvents = ['inventoryChanged-%s' % inventoryId]
                for stackId in stackIds:
                    self.ammoEvents.append('inventoryQuantity-%s-%s' % (inventoryId, stackId))
                    self.ammoEvents.append('inventoryLimit-%s-%s' % (inventoryId, stackId))
                for event in self.ammoEvents:
                    self.accept(event, self.refreshAmmo)

        for row in self.ammoRows:
            row.destroy()
        self.ammoRows = []
        if not inventory or (not inventory.isReady() and inventory is not readyInventory):
            labels = [PLocalizer.AmmoInventoryLoading]
        else:
            labels = [PLocalizer.AmmoInventoryRow % (
                PLocalizer.InventoryTypeNames[repId], PLocalizer.InventoryTypeNames[ammoId], quantity, limit)
                for repId, ammoId, quantity, limit in self.getAmmoStocks(inventory)]
            if not labels:
                labels = [PLocalizer.AmmoInventoryEmpty]
        for index, label in enumerate(labels):
            row = DirectLabel(
                parent=self.ammoList.getCanvas(), relief=None, text=label,
                text_align=TextNode.ALeft, text_fg=PiratesGuiGlobals.TextFG1,
                text_scale=0.032, pos=(0.02, 0, -0.045 - 0.065 * index))
            self.ammoRows.append(row)
        self.ammoList['canvasSize'] = (0, 0.91, -max(0.98, len(labels) * 0.065), 0)

    def tonicCallback(self, skillId):
        localAvatar.guiMgr.combatTray.trySkill(InventoryType.UseItem, skillId, 0)

    def rePanel(self, inventory):
        weapons = [
            (InventoryType.CutlassWeaponL1, InventoryType.CutlassWeaponL2, InventoryType.CutlassWeaponL3, InventoryType.CutlassWeaponL4, InventoryType.CutlassWeaponL5, InventoryType.CutlassWeaponL6),
            (InventoryType.PistolWeaponL1, InventoryType.PistolWeaponL2, InventoryType.PistolWeaponL3, InventoryType.PistolWeaponL4, InventoryType.PistolWeaponL5, InventoryType.PistolWeaponL6),
            (InventoryType.DollWeaponL1, InventoryType.DollWeaponL2, InventoryType.DollWeaponL3, InventoryType.DollWeaponL4, InventoryType.DollWeaponL5, InventoryType.DollWeaponL6),
            (InventoryType.DaggerWeaponL1, InventoryType.DaggerWeaponL2, InventoryType.DaggerWeaponL3, InventoryType.DaggerWeaponL4, InventoryType.DaggerWeaponL5, InventoryType.DaggerWeaponL6),
            (InventoryType.GrenadeWeaponL1, InventoryType.GrenadeWeaponL2, InventoryType.GrenadeWeaponL3, InventoryType.GrenadeWeaponL4, InventoryType.GrenadeWeaponL5, InventoryType.GrenadeWeaponL6),
            (InventoryType.WandWeaponL1, InventoryType.WandWeaponL2, InventoryType.WandWeaponL3, InventoryType.WandWeaponL4, InventoryType.WandWeaponL5, InventoryType.WandWeaponL6)]
        avWeapons = localAvatar.equippedWeapons
        for weaponList in weapons:
            quantity = 0
            weaponId = weaponList[0]
            for wid in weaponList:
                if wid in avWeapons:
                    weaponId = wid
                    quantity = 1
                    break
            
            key = WeaponGlobals.getWeaponKey(weaponId)
            if key:
                panel = WeaponPanel.WeaponPanel((weaponId, quantity), key)
                panel.reparentTo(self)
                panel.setZ(PiratesGuiGlobals.InventoryPanelHeight - 0.18 - key * panel.height)
                repCat = WeaponGlobals.getRepId(weaponId)
                self.weaponPanels[repCat] = panel
        
        items = inventory.getConsumables()
        for i in range(len(InventoryType.Potions) - 1):
            tonicId = InventoryType.Potions[i]
            if items.get(tonicId):
                button = SkillButton(tonicId, self.tonicCallback, items.get(tonicId), showQuantity = True, showHelp = True, showRing = True)
            else:
                button = SkillButton(tonicId, self.tonicCallback, 0, showQuantity = True, showHelp = True, showRing = True)
            button.skillButton['geom_scale'] = 0.1
            button.reparentTo(self)
            button.setPos(0.18 * i + 0.18, 0, 0.13)
            self.tonicButtons[tonicId] = button
        self.refreshAmmo(readyInventory=inventory)

    def refreshList(self, newWeaponId = None):
        if self.inventoryReadyEvent:
            self.ignore(self.inventoryReadyEvent)
            self.inventoryReadyEvent = None
        for panel in list(self.weaponPanels.values()):
            panel.destroy()
        self.weaponPanels.clear()
        
        for panel in list(self.tonicButtons.values()):
            panel.destroy()
        self.tonicButtons.clear()
        
        inventory = localAvatar.getInventory()
        if inventory:
            if inventory.isReady():
                self.rePanel(inventory)
            else:
                self.inventoryReadyEvent = 'inventoryReady-%s' % inventory.getDoId()
                self.acceptOnce(self.inventoryReadyEvent, self.inventoryReady)
                self.refreshAmmo()
        else:
            self.refreshAmmo()

    def inventoryReady(self, inventory):
        self.inventoryReadyEvent = None
        if localAvatar.getInventory() is not inventory:
            self.refreshList()
            return
        self.rePanel(inventory)

    def destroy(self):
        if self.inventoryReadyEvent:
            self.ignore(self.inventoryReadyEvent)
            self.inventoryReadyEvent = None
        self.closeAmmo()
        InventoryPage.InventoryPage.destroy(self)
    
    def updateTonics(self):
        if not hasattr(base, 'localAvatar'):
            return
        
        inv = localAvatar.getInventory()
        if not inv:
            return
        
        items = inv.getConsumables()
        for i in range(len(InventoryType.Potions) - 1):
            tonicId = InventoryType.Potions[i]
            tonicAmt = inv.getStackQuantity(tonicId)
            if tonicId in self.tonicButtons:
                self.tonicButtons[tonicId].updateQuantity(tonicAmt)
                self.tonicButtons[tonicId].checkAmount()
        


