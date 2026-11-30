from direct.gui.DirectGui import *
from direct.directnotify import DirectNotifyGlobal
from panda3d.core import *
from pirates.piratesgui import PiratesGuiGlobals
from pirates.piratesgui import InventoryPage
from pirates.piratesbase import PLocalizer
from pirates.makeapirate import ClothingGlobals
from pirates.makeapirate import JewelryGlobals
from pirates.makeapirate import TattooGlobals
from pirates.map.SceneBuffer import SceneBuffer
from pirates.piratesgui import WardrobePreview


class ClothingPage(InventoryPage.InventoryPage):
    notify = DirectNotifyGlobal.directNotify.newCategory('ClothingPage')
    ClothingSlots = (
        (ClothingGlobals.HAT, PLocalizer.Hat),
        (ClothingGlobals.SHIRT, PLocalizer.Shirt),
        (ClothingGlobals.VEST, PLocalizer.Vest),
        (ClothingGlobals.COAT, PLocalizer.Coat),
        (ClothingGlobals.PANT, PLocalizer.Pants),
        (ClothingGlobals.BELT, PLocalizer.Belt),
        (ClothingGlobals.SHOE, PLocalizer.Shoes))
    JewelrySlots = tuple(
        (slot, PLocalizer.WardrobeJewelrySlotNames[slot])
        for slot in JewelryGlobals.JewelryTypes)
    TattooSlots = (
        (TattooGlobals.ZONE1, PLocalizer.TattooChest),
        (TattooGlobals.ZONE2, PLocalizer.TattooLeftArm),
        (TattooGlobals.ZONE3, PLocalizer.TattooRightArm),
        (TattooGlobals.ZONE4, PLocalizer.TattooFace))
    ClothingDNA = {
        ClothingGlobals.HAT: ('hat', 'hatTexture', 'hatColor'),
        ClothingGlobals.SHIRT: ('shirt', 'shirtTexture', 'shirtColor'),
        ClothingGlobals.VEST: ('vest', 'vestTexture', 'vestColor'),
        ClothingGlobals.COAT: ('coat', 'coatTexture', 'coatColor'),
        ClothingGlobals.PANT: ('pant', 'pantTexture', 'pantColor'),
        ClothingGlobals.BELT: ('belt', 'beltTexture', 'sashColor'),
        ClothingGlobals.SHOE: ('shoe', 'shoeTexture', 'shoeColor')}
    ClothingMinimum = {
        ClothingGlobals.PANT: PLocalizer.WardrobePantsRequired}

    def __init__(self):
        InventoryPage.InventoryPage.__init__(self)
        self.initialiseoptions(ClothingPage)
        self.mode = 'garb'
        self.selectedSlot = ClothingGlobals.HAT
        self.selectedItem = None
        self.clothing = []
        self.jewelry = []
        self.tattoos = []
        self.tattoosLoaded = False
        self.wardrobeLoaded = False
        self.searchText = ''
        self.itemRows = []
        self.slotButtons = []
        self.previewScene = None
        self.previewBuffer = None
        self.previewModel = None
        self.previewOwner = None
        self.previewBusy = False
        self.previewDirty = False
        self.previewError = False
        self.previewCard = None
        self.previewHeading = 0
        self.previewZoom = 0
        self.destroyed = False
        self.createGui()

    def listenAppearanceUpdates(self, avatar):
        self.accept(avatar.uniqueName('accessoriesUpdate'), self.handleAppearanceUpdate)
        self.accept(avatar.uniqueName('jewelryUpdate'), self.handleAppearanceUpdate)
        self.accept(avatar.uniqueName('tattooUpdate'), self.handleAppearanceUpdate)

    def createGui(self):
        self.modeButtons = {
            'garb': DirectButton(parent=self, relief=DGG.GROOVE,
                                 frameColor=(0.26, 0.24, 0.21, 0.8),
                                 frameSize=(-0.15, 0.15, -0.045, 0.045),
                                 text=PLocalizer.WardrobeGarb,
                                 text_fg=PiratesGuiGlobals.TextFG1, text_scale=0.035,
                                 pos=(0.2, 0, 1.24), command=self.setMode, extraArgs=['garb']),
            'trinkets': DirectButton(parent=self, relief=DGG.GROOVE,
                                     frameColor=(0.26, 0.24, 0.21, 0.8),
                                     frameSize=(-0.15, 0.15, -0.045, 0.045),
                                     text=PLocalizer.WardrobeTrinkets,
                                     text_fg=PiratesGuiGlobals.TextFG1, text_scale=0.035,
                                     pos=(0.54, 0, 1.24), command=self.setMode, extraArgs=['trinkets']),
            'tattoos': DirectButton(parent=self, relief=DGG.GROOVE,
                                    frameColor=(0.26, 0.24, 0.21, 0.8),
                                    frameSize=(-0.15, 0.15, -0.045, 0.045),
                                    text=PLocalizer.WardrobeTattoos,
                                    text_fg=PiratesGuiGlobals.TextFG1, text_scale=0.035,
                                    pos=(0.88, 0, 1.24), command=self.setMode, extraArgs=['tattoos'])}
        self.previewFrame = DirectFrame(parent=self, relief=DGG.GROOVE,
                                        frameColor=(0.16, 0.15, 0.13, 1),
                                        frameSize=(-0.23, 0.23, -0.35, 0.35),
                                        pos=(0.54, 0, 0.77))
        self.zoomOutButton = DirectButton(
            parent=self, relief=DGG.GROOVE, frameColor=(0.26, 0.24, 0.21, 0.9),
            frameSize=(-0.025, 0.025, -0.025, 0.025), text='-',
            text_fg=PiratesGuiGlobals.TextFG1, text_scale=0.035, text_pos=(0, -0.012),
            pos=(0.64, 0, 1.07), sortOrder=5, command=self.zoomPreview, extraArgs=[-1])
        self.zoomInButton = DirectButton(
            parent=self, relief=DGG.GROOVE, frameColor=(0.26, 0.24, 0.21, 0.9),
            frameSize=(-0.025, 0.025, -0.025, 0.025), text='+',
            text_fg=PiratesGuiGlobals.TextFG1, text_scale=0.035, text_pos=(0, -0.012),
            pos=(0.71, 0, 1.07), sortOrder=5, command=self.zoomPreview, extraArgs=[1])
        self.rotateLeftButton = DirectButton(
            parent=self, relief=DGG.GROOVE, frameColor=(0.26, 0.24, 0.21, 0.9),
            frameSize=(-0.04, 0.04, -0.025, 0.025), text='<',
            text_fg=PiratesGuiGlobals.TextFG1, text_scale=0.035, text_pos=(0, -0.012),
            pos=(0.45, 0, 0.46), sortOrder=5, command=self.rotatePreview, extraArgs=[-45])
        self.rotateRightButton = DirectButton(
            parent=self, relief=DGG.GROOVE, frameColor=(0.26, 0.24, 0.21, 0.9),
            frameSize=(-0.04, 0.04, -0.025, 0.025), text='>',
            text_fg=PiratesGuiGlobals.TextFG1, text_scale=0.035, text_pos=(0, -0.012),
            pos=(0.63, 0, 0.46), sortOrder=5, command=self.rotatePreview, extraArgs=[45])
        self.slotHeading = DirectLabel(parent=self, relief=None,
                                       text=PLocalizer.WardrobeTitle,
                                       text_fg=PiratesGuiGlobals.TextFG1, text_scale=0.032,
                                       text_align=TextNode.ACenter, pos=(0.54, 0, 1.12))
        self.itemHeading = DirectLabel(parent=self, relief=None,
                                       text=PLocalizer.WardrobeSelectSlot,
                                       text_fg=PiratesGuiGlobals.TextFG1, text_scale=0.028,
                                       text_align=TextNode.ACenter, pos=(0.54, 0, 0.41))
        self.searchLabel = DirectLabel(parent=self, relief=None,
                                       text=PLocalizer.WardrobeSearch,
                                       text_fg=PiratesGuiGlobals.TextFG1, text_scale=0.022,
                                       text_align=TextNode.ACenter, pos=(0.16, 0, 0.365))
        self.searchEntry = DirectEntry(parent=self, relief=DGG.GROOVE,
                                       frameColor=(0.16, 0.15, 0.13, 1),
                                       text_fg=PiratesGuiGlobals.TextFG1, scale=0.027,
                                       width=16, numLines=1, overflow=1, focus=0,
                                       cursorKeys=1, suppressKeys=1, autoCapitalize=0,
                                       pos=(0.3, 0, 0.365), command=self.applySearch)
        self.clearSearchButton = DirectButton(parent=self, relief=DGG.GROOVE,
                                               frameColor=(0.26, 0.24, 0.21, 0.8),
                                               frameSize=(-0.1, 0.1, -0.025, 0.025),
                                               text=PLocalizer.WardrobeClearSearch,
                                               text_fg=PiratesGuiGlobals.TextFG1, text_scale=0.025,
                                               pos=(0.87, 0, 0.37), command=self.clearSearch)
        self.itemFrame = DirectScrolledFrame(
            parent=self, relief=None, state=DGG.NORMAL, manageScrollBars=0,
            autoHideScrollBars=1, frameSize=(0, 0.98, -0.22, 0),
            canvasSize=(0, 0.94, -0.36, 0), pos=(0.05, 0, 0.30),
            verticalScroll_relief=None,
            verticalScroll_frameSize=(0, PiratesGuiGlobals.ScrollbarSize, 0, 0.22),
            verticalScroll_image_pos=(0.96, 0, -0.11),
            verticalScroll_image_scale=(0.32, 1, 0.7),
            verticalScroll_resizeThumb=0)
        self.accept('press-wheel_up-%s' % self.itemFrame.guiId, self.scrollItems, [-0.1])
        self.accept('press-wheel_down-%s' % self.itemFrame.guiId, self.scrollItems, [0.1])
        self.status = DirectLabel(parent=self, relief=None, text='',
                                  text_fg=PiratesGuiGlobals.TextFG1, text_scale=0.025,
                                  text_align=TextNode.ACenter, text_wordwrap=28,
                                  pos=(0.54, 0, 0.035), textMayChange=1)
        self.equipButton = DirectButton(parent=self, relief=DGG.GROOVE,
                                        frameColor=(0.2, 0.5, 0.2, 0.9),
                                        frameSize=(-0.15, 0.15, -0.04, 0.04),
                                        text=PLocalizer.TailorEquip,
                                        text_fg=PiratesGuiGlobals.TextFG1, text_scale=0.03,
                                        pos=(0.78, 0, 0.035), command=self.equipSelected)
        self.removeButton = DirectButton(parent=self, relief=DGG.GROOVE,
                                         frameColor=(0.26, 0.24, 0.21, 0.8),
                                         frameSize=(-0.15, 0.15, -0.04, 0.04),
                                         text=PLocalizer.TailorRemove,
                                         text_fg=PiratesGuiGlobals.TextFG1, text_scale=0.03,
                                         pos=(0.3, 0, 0.035), command=self.removeSelected)
        self.createSlotButtons()
        self.refreshItems()

    def createSlotButtons(self):
        for button in self.slotButtons:
            button.destroy()
        self.slotButtons = []
        slots = self.getSlots()
        for index, (slotId, label) in enumerate(slots):
            column = index // 4
            row = index % 4
            x = (0.16, 0.92)[column]
            button = DirectButton(parent=self, relief=DGG.GROOVE,
                                  frameColor=(0.26, 0.24, 0.21, 0.8),
                                  frameSize=(-0.14, 0.14, -0.05, 0.05),
                                  text=label, text_fg=PiratesGuiGlobals.TextFG1,
                                  text_scale=0.023, textMayChange=1,
                                  pos=(x, 0, 0.98 - row * 0.17),
                                  command=self.selectSlot, extraArgs=[slotId])
            self.slotButtons.append(button)
        if slots:
            self.selectedSlot = slots[0][0]

    def getSlots(self):
        if self.mode == 'tattoos':
            return list(self.TattooSlots)
        return list(self.ClothingSlots if self.mode == 'garb' else self.JewelrySlots)

    def setMode(self, mode):
        if mode not in ('garb', 'trinkets', 'tattoos') or mode == self.mode:
            return
        self.mode = mode
        self.selectedItem = None
        self.itemFrame.verticalScroll['value'] = 0
        self.createSlotButtons()
        if mode == 'tattoos':
            self.requestWardrobe()
        self.refreshItems()
        self.refreshPreview()

    def selectSlot(self, slot):
        self.selectedSlot = slot
        self.selectedItem = None
        self.itemFrame.verticalScroll['value'] = 0
        self.refreshItems()
        self.refreshPreview()

    @staticmethod
    def getClothingSlot(uid):
        item = ClothingGlobals.getItemById(uid)
        if not item:
            return None
        return item[ClothingGlobals.TYPE_INDEX]

    @staticmethod
    def getJewelrySlot(uid):
        return (int(uid) // 10000) % 8

    @staticmethod
    def filterClothing(clothing, slot):
        result = []
        for entry in clothing:
            if len(entry) < 2:
                continue
            uid, colorId = int(entry[0]), int(entry[1])
            if ClothingPage.getClothingSlot(uid) == slot:
                result.append((uid, colorId))
        return result

    @staticmethod
    def filterJewelry(jewelry, slot):
        result = []
        for uid in jewelry:
            uid = int(uid)
            if uid not in JewelryGlobals.jewelry_id:
                ClothingPage.notify.warning('Ignoring unknown wardrobe jewelry %d' % uid)
            elif ClothingPage.getJewelrySlot(uid) == slot:
                result.append(uid)
        return result

    @staticmethod
    def filterTattoos(tattoos, slot):
        return [uid for uid in tattoos if uid in TattooGlobals.tattoos and
                TattooGlobals.tattoos[uid][0] == slot]

    def setTattoos(self, tattoos):
        self.tattoos = list(tattoos)
        self.tattoosLoaded = True
        if not getattr(self, 'destroyed', False):
            self.refreshItems()

    def setWardrobe(self, clothing, jewelry):
        self.clothing = [tuple(item[:3]) for item in clothing if len(item) >= 2]
        self.jewelry = list(jewelry)
        self.wardrobeLoaded = True
        if not getattr(self, 'destroyed', False):
            self.refreshItems()

    def requestWardrobe(self):
        if not hasattr(base, 'localAvatar') or not base.localAvatar:
            return
        base.localAvatar.sendUpdate('requestWardrobe', [])
        if self.mode == 'tattoos':
            base.localAvatar.sendUpdate('requestWardrobeTattoos', [])

    def show(self):
        InventoryPage.InventoryPage.show(self)
        self.requestWardrobe()
        self.refreshItems()
        self.createPreview()

    def hide(self):
        self.slideCloseCallback()
        InventoryPage.InventoryPage.hide(self)

    def slideOpenCallback(self):
        self.createPreview()

    def slideCloseCallback(self):
        self.searchEntry['focus'] = 0
        if self.previewBuffer:
            self.previewBuffer.disable()

    def destroy(self):
        if getattr(self, 'destroyed', False):
            return
        self.destroyed = True
        self.ignoreAll()
        for row in self.itemRows:
            row.destroy()
        widgets = list(self.slotButtons) + list(self.modeButtons.values()) + [
            self.previewFrame, self.slotHeading, self.itemHeading, self.itemFrame,
            self.rotateLeftButton, self.rotateRightButton,
            self.zoomOutButton, self.zoomInButton,
            self.searchLabel, self.searchEntry, self.clearSearchButton,
            self.status, self.equipButton, self.removeButton]
        for widget in widgets:
            widget.destroy()
        self.itemRows = []
        self.slotButtons = []
        if not self.previewBusy:
            self.destroyPreviewActors()
        self.destroyPreviewScene()
        InventoryPage.InventoryPage.destroy(self)

    def createPreview(self):
        try:
            if not self.previewBuffer:
                self.previewScene = NodePath('wardrobe-preview-scene')
                self.previewBuffer = SceneBuffer(
                    'wardrobe-preview', size=(320, 512),
                    clearColor=Vec4(0.16, 0.15, 0.13, 1),
                    sceneGraph=self.previewScene)
                self.previewBuffer.camera.node().setScene(self.previewScene)
                self.previewBuffer.camLens.setAspectRatio(0.625)
                self.updatePreviewCamera()
                ambient = AmbientLight('wardrobe-preview-ambient')
                ambient.setColor(Vec4(0.8, 0.8, 0.8, 1))
                self.previewScene.setLight(self.previewScene.attachNewNode(ambient))
                directional = DirectionalLight('wardrobe-preview-directional')
                directional.setColor(Vec4(0.6, 0.6, 0.6, 1))
                directionalNP = self.previewScene.attachNewNode(directional)
                directionalNP.setHpr(-45, -35, 0)
                self.previewScene.setLight(directionalNP)
                cardMaker = CardMaker('wardrobe-preview-card')
                cardMaker.setFrame(-0.21, 0.21, -0.33, 0.33)
                self.previewCard = NodePath(cardMaker.generate())
                self.previewCard.setTexture(self.previewBuffer.getTexture(), 1)
                self.previewCard.reparentTo(self)
                self.previewCard.setPos(0.54, 0, 0.77)
            self.previewBuffer.enable()
        except (OSError, RuntimeError) as error:
            self.destroyPreviewScene()
            if self.previewBusy:
                self.previewDirty = True
            else:
                self.destroyPreviewActors()
            self.previewError = True
            self.notify.warning('Wardrobe preview unavailable: %s' % error)
            self.updateSelectionState()
            return
        except Exception:
            self.destroyPreviewScene()
            if self.previewBusy:
                self.previewDirty = True
            else:
                self.destroyPreviewActors()
            raise
        self.refreshPreview()

    def destroyPreviewScene(self):
        if self.previewBuffer:
            self.previewBuffer.destroy()
            self.previewBuffer = None
        if self.previewScene:
            self.previewScene.removeNode()
            self.previewScene = None
        if self.previewCard:
            self.previewCard.removeNode()
            self.previewCard = None

    def refreshPreview(self):
        if (getattr(self, 'destroyed', False) or not getattr(self, 'previewBuffer', None)
                or self.isHidden() or not hasattr(base, 'localAvatar') or not base.localAvatar):
            return
        if self.previewBusy:
            self.previewDirty = True
            return
        # Human generation can yield while the page is changed or destroyed.
        self.previewBusy = True
        try:
            while not self.destroyed and self.previewBuffer and not self.isHidden():
                self.previewDirty = False
                style = base.localAvatar.style
                gender = style.getGender()
                if self.previewOwner and self.previewOwner.gender != gender:
                    self.destroyPreviewActors()
                if not self.previewOwner:
                    self.previewOwner = WardrobePreview.WardrobePreview(gender)
                actor = self.previewOwner.createActor(style, self.mode, self.selectedSlot,
                                                       self.selectedItem)
                if self.destroyed or self.isHidden() or self.previewDirty:
                    WardrobePreview.deleteActor(actor)
                    if self.destroyed or self.isHidden():
                        break
                    continue
                if self.previewModel:
                    WardrobePreview.deleteActor(self.previewModel)
                self.previewModel = actor
                actor.reparentTo(self.previewScene)
                actor.setPos(0, 0, 0)
                actor.setHpr(self.previewHeading, 0, 0)
                actor.setScale(1)
                self.previewError = False
                break
        except (OSError, RuntimeError) as error:
            self.destroyPreviewActors()
            self.previewError = True
            self.notify.warning('Wardrobe preview unavailable: %s' % error)
        except Exception:
            self.destroyPreviewActors()
            raise
        finally:
            self.previewBusy = False
            if self.destroyed or not self.previewBuffer:
                self.destroyPreviewActors()
            elif hasattr(self, 'status'):
                self.updateSelectionState()

    def destroyPreviewActors(self):
        actor, self.previewModel = self.previewModel, None
        owner, self.previewOwner = self.previewOwner, None
        try:
            WardrobePreview.deleteActor(actor)
        finally:
            if owner:
                owner.destroy()

    def rotatePreview(self, degrees):
        self.previewHeading = (self.previewHeading + degrees) % 360
        if self.previewModel:
            self.previewModel.setH(self.previewHeading)

    def zoomPreview(self, steps):
        self.previewZoom = max(0, min(3, self.previewZoom + steps))
        self.updatePreviewCamera()

    def updatePreviewCamera(self):
        if self.previewBuffer:
            distance = 1.0 - 0.1 * self.previewZoom
            self.previewBuffer.camera.setPos(0, 12 * distance, 3 + 3.5 * distance)
            self.previewBuffer.camera.lookAt(0, 0, 3)

    def handleAppearanceUpdate(self, *args):
        if getattr(self, 'destroyed', False):
            return
        self.refreshItems()
        if self.previewBuffer and not self.isHidden():
            self.refreshPreview()

    def applySearch(self, text):
        self.searchText = text.strip().casefold()
        self.itemFrame.verticalScroll['value'] = 0
        self.refreshItems()

    def clearSearch(self):
        self.searchEntry.enterText('')
        self.applySearch('')

    def scrollItems(self, amount):
        frame = self.itemFrame['frameSize']
        canvas = self.itemFrame['canvasSize']
        if canvas[3] - canvas[2] <= frame[3] - frame[2]:
            return
        scroll = self.itemFrame.verticalScroll
        scroll['value'] = max(0, min(1, scroll['value'] + amount))

    def refreshItems(self, *args):
        if getattr(self, 'destroyed', False):
            return
        for row in self.itemRows:
            self.ignore('press-wheel_up-%s' % row.guiId)
            self.ignore('press-wheel_down-%s' % row.guiId)
            row.destroy()
        self.itemRows = []
        if not hasattr(self, 'itemFrame'):
            return
        previousSelection = self.selectedItem
        loaded = self.tattoosLoaded if self.mode == 'tattoos' else self.wardrobeLoaded
        if not loaded:
            rows = [(PLocalizer.WardrobeLoading, None)]
        elif self.mode == 'garb':
            rows = [(self.getClothingLabel(uid, colorId), (uid, colorId))
                    for uid, colorId in self.filterClothing(self.clothing, self.selectedSlot)]
        elif self.mode == 'trinkets':
            rows = [(self.getJewelryLabel(uid), uid)
                    for uid in self.filterJewelry(self.jewelry, self.selectedSlot)]
        else:
            rows = [(TattooGlobals.tattoos[uid][3], uid)
                    for uid in self.filterTattoos(self.tattoos, self.selectedSlot)]
        if loaded and self.searchText:
            rows = [(label, item) for label, item in rows if self.searchText in label.casefold()]
            if not rows:
                rows = [(PLocalizer.WardrobeNoMatches, None)]
        if loaded and self.selectedItem is not None and not any(item == self.selectedItem for label, item in rows):
            self.selectedItem = None
        if loaded and not rows:
            rows = [(PLocalizer.TailorEmptyWardrobe, None)]
        wornItem = self.getWornItem()
        for index, (label, item) in enumerate(rows):
            if item is not None and item == wornItem:
                label = PLocalizer.WardrobeEquippedItem % label
            selected = item is not None and item == self.selectedItem
            row = DirectButton(parent=self.itemFrame.getCanvas(), relief=DGG.GROOVE,
                               frameColor=(0.2, 0.5, 0.2, 0.9) if selected else (0.26, 0.24, 0.21, 0.8),
                               frameSize=(0, 0.9, -0.045, 0.045),
                               text=label, text_align=TextNode.ALeft,
                               text_fg=PiratesGuiGlobals.TextFG1, text_scale=0.025,
                               text_pos=(0.025, -0.01), textMayChange=1,
                               pos=(0.01, 0, -0.1 * index - 0.05),
                               command=self.selectItem, extraArgs=[item])
            if item is None:
                row['state'] = DGG.DISABLED
            self.accept('press-wheel_up-%s' % row.guiId, self.scrollItems, [-0.1])
            self.accept('press-wheel_down-%s' % row.guiId, self.scrollItems, [0.1])
            self.itemRows.append(row)
        canvasHeight = max(0.1, len(rows) * 0.1)
        self.itemFrame['canvasSize'] = (0, 0.94, -canvasHeight, 0)
        self.itemHeading['text'] = self.getSlotLabel()
        self.updateSelectionState()
        if previousSelection != self.selectedItem:
            self.refreshPreview()

    def getSlotLabel(self):
        for slotId, label in self.getSlots():
            if slotId == self.selectedSlot:
                return label
        return PLocalizer.WardrobeSelectSlot

    def getClothingLabel(self, uid, colorId):
        color = PLocalizer.TailorColorStrings.get(colorId, '')
        item = ClothingGlobals.getItemById(uid)
        name = item[7] if item and len(item) > 7 else ClothingGlobals.getItemTypeName(uid)
        if color:
            return '%s %s' % (color, name)
        return name

    def getJewelryLabel(self, uid):
        return PLocalizer.JewelryStrings.get(uid % 10000, PLocalizer.Jewelry)

    def getWornItem(self):
        if not hasattr(base, 'localAvatar') or not base.localAvatar:
            return None
        style = base.localAvatar.style
        if self.mode == 'garb':
            clothes = style.clothes
            model, texture, color = self.ClothingDNA[self.selectedSlot]
            for uid, colorId in self.filterClothing(self.clothing, self.selectedSlot):
                item = ClothingGlobals.getItemById(uid)
                if item and item[1] == getattr(clothes, model) and item[2] == getattr(clothes, texture) and colorId == getattr(clothes, color):
                    return (uid, colorId)
        elif self.mode == 'tattoos':
            fieldName = TattooGlobals.TattooZoneFields[self.selectedSlot]
            worn = getattr(style, 'get' + fieldName)()
            if worn[0]:
                for uid in self.filterTattoos(self.tattoos, self.selectedSlot):
                    if TattooGlobals.tattoos[uid][1] == worn[0]:
                        return uid
        else:
            for slotId, label in self.JewelrySlots:
                if slotId == self.selectedSlot:
                    zone = self.getJewelryDNASlot(slotId)
                    worn = getattr(style, zone)()
                    if worn and worn[0]:
                        for uid in self.filterJewelry(self.jewelry, slotId):
                            item = JewelryGlobals.jewelry_id.get(uid)
                            if item and tuple(worn[:3]) == (item[0], item[4], item[5]):
                                return uid
                    break
        return None

    @staticmethod
    def getJewelryDNASlot(slot):
        return {
            JewelryGlobals.RBROW: 'getJewelryZone4',
            JewelryGlobals.LBROW: 'getJewelryZone3',
            JewelryGlobals.LEAR: 'getJewelryZone1',
            JewelryGlobals.REAR: 'getJewelryZone2',
            JewelryGlobals.NOSE: 'getJewelryZone5',
            JewelryGlobals.MOUTH: 'getJewelryZone6',
            JewelryGlobals.LHAND: 'getJewelryZone7',
            JewelryGlobals.RHAND: 'getJewelryZone8'}[slot]

    def selectItem(self, item):
        if item is not None:
            if self.mode == 'garb':
                owned = self.wardrobeLoaded and item in self.filterClothing(self.clothing, self.selectedSlot)
            elif self.mode == 'trinkets':
                owned = self.wardrobeLoaded and item in self.filterJewelry(self.jewelry, self.selectedSlot)
            else:
                owned = self.tattoosLoaded and item in self.filterTattoos(self.tattoos, self.selectedSlot)
            if not owned:
                return
        self.selectedItem = item
        self.refreshItems()
        self.refreshPreview()

    def updateSelectionState(self):
        activeColor = (0.2, 0.5, 0.2, 0.9)
        inactiveColor = (0.26, 0.24, 0.21, 0.8)
        for mode, button in self.modeButtons.items():
            button['frameColor'] = activeColor if mode == self.mode else inactiveColor
        for button, (slotId, label) in zip(self.slotButtons, self.getSlots()):
            button['frameColor'] = activeColor if slotId == self.selectedSlot else inactiveColor
        available = self.selectedItem is not None
        self.equipButton['state'] = DGG.NORMAL if available else DGG.DISABLED
        canRemove = self.mode != 'garb' or self.canRemoveClothing()
        self.removeButton['state'] = DGG.NORMAL if canRemove else DGG.DISABLED
        if self.previewError:
            self.status['text'] = PLocalizer.WardrobePreviewUnavailable
        elif self.mode == 'garb' and self.selectedSlot in self.ClothingMinimum:
            self.status['text'] = self.ClothingMinimum[self.selectedSlot]
        elif self.mode == 'garb' and not self.canRemoveClothing():
            self.status['text'] = PLocalizer.WardrobeStartingShirtRequired
        elif not available:
            self.status['text'] = PLocalizer.WardrobeChooseItem
        else:
            self.status['text'] = PLocalizer.WardrobeItemOwned

    def canRemoveClothing(self):
        if self.selectedSlot == ClothingGlobals.PANT:
            return False
        if self.selectedSlot == ClothingGlobals.SHIRT:
            return (hasattr(base, 'localAvatar') and base.localAvatar and
                    base.localAvatar.style.getGender() != 'f')
        return True

    def equipSelected(self):
        if self.selectedItem is None or not hasattr(base, 'localAvatar') or not base.localAvatar:
            return
        if self.mode == 'garb':
            uid, colorId = self.selectedItem
            base.localAvatar.sendUpdate('requestWardrobeClothing', [uid, colorId, self.selectedSlot])
        elif self.mode == 'tattoos':
            base.localAvatar.sendUpdate('requestWardrobeTattoo', [self.selectedSlot, self.selectedItem])
        else:
            base.localAvatar.sendUpdate('requestWardrobeJewelry', [self.selectedSlot, self.selectedItem])
        self.requestWardrobe()

    def removeSelected(self):
        if not hasattr(base, 'localAvatar') or not base.localAvatar:
            return
        if self.mode == 'garb':
            if not self.canRemoveClothing():
                return
            base.localAvatar.sendUpdate('requestWardrobeClothing', [0, 0, self.selectedSlot])
        elif self.mode == 'tattoos':
            base.localAvatar.sendUpdate('requestWardrobeTattoo', [self.selectedSlot, -1])
        else:
            base.localAvatar.sendUpdate('requestWardrobeJewelry', [self.selectedSlot, -1])
        self.selectedItem = None
        self.requestWardrobe()
        self.refreshItems()
        self.refreshPreview()
