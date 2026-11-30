import builtins
import os
import subprocess
import sys
from types import SimpleNamespace
from pathlib import Path

import pytest

from pirates.makeapirate import ClothingGlobals, JewelryGlobals, TattooGlobals
from pirates.piratesgui.ClothingPage import ClothingPage


def clothing_uid(slot):
    return next(uid for uid, item in ClothingGlobals.UNIQUE_ID.items() if item[0] == slot)


def test_filter_clothing_by_slot_and_keep_color_variants():
    shirt = clothing_uid(ClothingGlobals.SHIRT)
    pants = clothing_uid(ClothingGlobals.PANT)

    result = ClothingPage.filterClothing([
        [shirt, 2, 1],
        [pants, 4, 0],
        [999999, 0, 0],
        [shirt],
    ], ClothingGlobals.SHIRT)

    assert result == [(shirt, 2)]


def test_filter_jewelry_handles_male_and_female_slot_ids():
    owned = [0, 10000, 80000, 89999, 90004, 150001]

    assert ClothingPage.filterJewelry(owned, 0) == [0, 80000]
    assert ClothingPage.filterJewelry(owned, 1) == [10000, 90004]
    assert ClothingPage.filterJewelry(owned, 7) == [150001]

def test_tattoo_slots_filter_owned_ids_and_use_authoritative_appearance(monkeypatch):
    page = ClothingPage.__new__(ClothingPage)
    page.mode = 'tattoos'
    page.selectedSlot = TattooGlobals.ZONE2
    arm = next(uid for uid, item in TattooGlobals.tattoos.items() if item[0] == TattooGlobals.ZONE2)
    chest = next(uid for uid, item in TattooGlobals.tattoos.items() if item[0] == TattooGlobals.ZONE1)
    page.tattoos = [arm, chest, -1, 999999]
    assert ClothingPage.filterTattoos(page.tattoos, TattooGlobals.ZONE2) == [arm]
    style = SimpleNamespace(getTattooZone2=lambda: TattooGlobals.getTattooDNA('m', arm))
    monkeypatch.setattr(builtins, 'base', SimpleNamespace(localAvatar=SimpleNamespace(style=style)), raising=False)
    assert page.getWornItem() == arm
    style.getTattooZone2 = lambda: TattooGlobals.getTattooDNA('m', -1)
    assert page.getWornItem() is None


def test_tattoo_equip_and_removal_send_requests_without_mutating_style(monkeypatch):
    updates = []
    avatar = SimpleNamespace(sendUpdate=lambda field, args: updates.append((field, args)))
    monkeypatch.setattr(builtins, 'base', SimpleNamespace(localAvatar=avatar), raising=False)
    page = ClothingPage.__new__(ClothingPage)
    page.mode = 'tattoos'
    page.selectedSlot = TattooGlobals.ZONE2
    page.selectedItem = next(uid for uid, item in TattooGlobals.tattoos.items()
                             if item[0] == TattooGlobals.ZONE2)
    page.itemRows = []
    page.equipSelected()
    assert updates == [
        ('requestWardrobeTattoo', [TattooGlobals.ZONE2, page.selectedItem]),
        ('requestWardrobe', []),
        ('requestWardrobeTattoos', [])]
    updates.clear()
    page.removeSelected()
    assert updates == [
        ('requestWardrobeTattoo', [TattooGlobals.ZONE2, -1]),
        ('requestWardrobe', []),
        ('requestWardrobeTattoos', [])]
    assert page.selectedItem is None


def test_trinket_slots_match_the_jewelry_equip_protocol():
    page = ClothingPage.__new__(ClothingPage)
    page.mode = 'trinkets'

    assert page.getSlots() == [
        (0, 'Right brow'),
        (1, 'Left brow'),
        (2, 'Left ear'),
        (3, 'Right ear'),
        (4, 'Nose'),
        (5, 'Mouth'),
        (6, 'Left hand'),
        (7, 'Right hand')]


def test_equipped_jewelry_uses_model_and_colors_not_uid_suffix(monkeypatch):
    item = JewelryGlobals.jewelry_id[20004]
    style = SimpleNamespace(getJewelryZone1=lambda: [item[0], item[4], item[5]])
    monkeypatch.setattr(builtins, 'base', SimpleNamespace(localAvatar=SimpleNamespace(style=style)), raising=False)
    page = ClothingPage.__new__(ClothingPage)
    page.mode = 'trinkets'
    page.selectedSlot = JewelryGlobals.LEAR
    page.jewelry = [20005, 20004]
    assert page.getWornItem() == 20004


def test_wardrobe_response_updates_data_even_without_visible_widgets():
    page = ClothingPage.__new__(ClothingPage)
    page.itemRows = []
    page.wardrobeLoaded = False
    shirt = clothing_uid(ClothingGlobals.SHIRT)

    page.setWardrobe([[shirt, 2, 1]], [80000, 90004])

    assert page.wardrobeLoaded
    assert page.clothing == [(shirt, 2, 1)]
    assert page.jewelry == [80000, 90004]


def test_equip_actions_use_the_wardrobe_protocol(monkeypatch):
    class Avatar:
        def __init__(self):
            self.updates = []

        def sendUpdate(self, field, args):
            self.updates.append((field, args))

    avatar = Avatar()
    monkeypatch.setattr(builtins, 'base', SimpleNamespace(localAvatar=avatar), raising=False)
    page = ClothingPage.__new__(ClothingPage)
    page.mode = 'garb'
    page.selectedSlot = ClothingGlobals.SHIRT
    page.selectedItem = (clothing_uid(ClothingGlobals.SHIRT), 3)

    page.equipSelected()

    assert avatar.updates == [
        ('requestWardrobeClothing', [page.selectedItem[0], 3, ClothingGlobals.SHIRT]),
        ('requestWardrobe', [])]

def test_removal_preserves_required_pants_and_female_starting_shirt(monkeypatch):
    page = ClothingPage.__new__(ClothingPage)
    page.mode = 'garb'
    page.selectedSlot = ClothingGlobals.PANT
    assert not page.canRemoveClothing()

    avatar = SimpleNamespace(style=SimpleNamespace(getGender=lambda: 'f'))
    monkeypatch.setattr(builtins, 'base', SimpleNamespace(localAvatar=avatar), raising=False)
    page.selectedSlot = ClothingGlobals.SHIRT
    assert not page.canRemoveClothing()

    avatar.style.getGender = lambda: 'm'
    assert page.canRemoveClothing()


def test_offscreen_page_lifecycle_and_late_wardrobe_response():
    root = Path(__file__).resolve().parents[3]
    script = """
import builtins
from panda3d.core import loadPrcFile, loadPrcFileData
loadPrcFile('config/general.prc')
loadPrcFileData('', 'window-type none')
from direct.showbase.ShowBase import ShowBase
base = ShowBase()

class Style:
    clothes = type('Clothes', (), {
        'hat': 0, 'hatTexture': 0, 'hatColor': 0,
        'shirt': 0, 'shirtTexture': 0, 'shirtColor': 0,
        'vest': 0, 'vestTexture': 0, 'vestColor': 0,
        'coat': 0, 'coatTexture': 0, 'coatColor': 0,
        'pant': 0, 'pantTexture': 0, 'pantColor': 0,
        'belt': 0, 'beltTexture': 0, 'sashColor': 0,
        'shoe': 0, 'shoeTexture': 0, 'shoeColor': 0})()
    def getGender(self): return 'm'
    def getJewelryZone1(self): return [0, 0, 0]
    def getJewelryZone2(self): return [0, 0, 0]
    def getJewelryZone3(self): return [0, 0, 0]
    def getJewelryZone4(self): return [0, 0, 0]
    def getJewelryZone5(self): return [0, 0, 0]
    def getJewelryZone6(self): return [0, 0, 0]
    def getJewelryZone7(self): return [0, 0, 0]
    def getJewelryZone8(self): return [0, 0, 0]
    def getTattooChest(self): return [0, 0.5, 0.5, 1, 0, 0]

class Avatar:
    def __init__(self):
        self.style = Style()
        self.updates = []
    def uniqueName(self, name): return name
    def sendUpdate(self, field, args): self.updates.append((field, args))
    def copyTo(self, parent): return parent.attachNewNode('avatar-preview')

base.localAvatar = None
if hasattr(builtins, 'localAvatar'):
    del builtins.localAvatar
from pirates.makeapirate import ClothingGlobals, TattooGlobals
from pirates.piratesbase import PLocalizer
from panda3d.core import Camera, NodePath, Texture
from pirates.piratesgui import ClothingPage as clothingPageModule
class PreviewOwner:
    def __init__(self, gender): self.gender = gender
    def createActor(self, style, mode, slot, item):
        return base.localAvatar.copyTo(NodePath('preview-parent'))
    def destroy(self): pass
clothingPageModule.WardrobePreview.WardrobePreview = PreviewOwner
clothingPageModule.WardrobePreview.deleteActor = lambda actor: actor.removeNode() if actor else None
class PreviewBuffer:
    def __init__(self, name, size, clearColor, sceneGraph):
        self.camera = sceneGraph.attachNewNode(Camera('preview-camera'))
        self.camLens = type('Lens', (), {'setAspectRatio': lambda self, ratio: None})()
        self.texture = Texture(name)
        self.enabled = False
        self.destroyed = False
    def enable(self): self.enabled = True
    def disable(self): self.enabled = False
    def getTexture(self): return self.texture
    def destroy(self): self.destroyed = True
previewBuffers = []
def makePreviewBuffer(*args, **kwargs):
    previewBuffers.append(PreviewBuffer(*args, **kwargs))
    return previewBuffers[-1]
clothingPageModule.SceneBuffer = makePreviewBuffer
from pirates.piratesgui.ClothingPage import ClothingPage
page = ClothingPage()
base.localAvatar = Avatar()
builtins.localAvatar = base.localAvatar
page.listenAppearanceUpdates(base.localAvatar)
holder = base.aspect2d.attachNewNode('hidden-chest')
page.reparentTo(holder)
holder.hide()
page.show()
assert base.localAvatar.updates == [('requestWardrobe', [])]
assert page.previewModel is None
holder.show()
page.slideOpenCallback()
assert page.previewModel is not None and previewBuffers[-1].enabled
for event in ('accessoriesUpdate', 'jewelryUpdate', 'tattooUpdate'):
    previousPreview = page.previewModel
    base.messenger.send(event)
    assert previousPreview.isEmpty() and page.previewModel is not None
previousPreview = page.previewModel
page.searchEntry['focus'] = 1
page.slideCloseCallback()
assert not page.searchEntry['focus'] and not previewBuffers[-1].enabled
holder.hide()
base.messenger.send('accessoriesUpdate')
holder.show()
page.slideOpenCallback()
assert previousPreview.isEmpty() and page.previewModel is not None and previewBuffers[-1].enabled
assert page.previewBuffer.camera.node().getScene() == page.previewScene
originalDistance = page.previewBuffer.camera.getY()
page.zoomInButton.commandFunc(None)
assert page.previewBuffer.camera.getY() < originalDistance
for _ in range(10):
    page.zoomInButton.commandFunc(None)
closestDistance = page.previewBuffer.camera.getY()
page.zoomInButton.commandFunc(None)
assert page.previewBuffer.camera.getY() == closestDistance
for _ in range(10):
    page.zoomOutButton.commandFunc(None)
assert page.previewBuffer.camera.getY() == originalDistance
page.zoomInButton.commandFunc(None)
zoomedDistance = page.previewBuffer.camera.getY()
page.rotateLeftButton.commandFunc(None)
assert page.previewModel.getH() % 360 == 315
previousPreview = page.previewModel
base.messenger.send('accessoriesUpdate')
assert previousPreview.isEmpty()
assert page.previewModel.getH() % 360 == 315
page.rotateRightButton.commandFunc(None)
assert page.previewModel.getH() % 360 == 0
page.rotateRightButton.commandFunc(None)
assert page.previewModel.getH() % 360 == 45
page.searchEntry.enterText('shirt')
page.searchEntry.commandFunc(None)
assert page.itemRows[0]['text'] == PLocalizer.WardrobeLoading
page.clearSearch()
page.searchEntry['focus'] = 1
page.hide()
assert not previewBuffers[-1].enabled
assert not page.searchEntry['focus']
page.show()
assert page.previewModel.getH() % 360 == 45
assert page.previewBuffer.camera.getY() == zoomedDistance
shirt = next(uid for uid, item in ClothingGlobals.UNIQUE_ID.items() if item[0] == ClothingGlobals.SHIRT)
page.setWardrobe([[shirt, 2, 0], [shirt, 3, 0]], [80000])
assert page.wardrobeLoaded
page.selectSlot(ClothingGlobals.SHIRT)
assert len(page.itemRows) == 2 and page.itemRows[0]['state'] == 'normal'
page.selectItem((shirt, 2))
page.setWardrobe([[shirt, 3, 0], [shirt, 2, 0]], [80000])
assert page.selectedItem == (shirt, 2) and page.equipButton['state'] == 'normal'
page.setWardrobe([[shirt, 3, 0]], [80000])
assert page.selectedItem is None and page.equipButton['state'] == 'disabled'
page.setWardrobe([[shirt, 2, 0], [shirt, 3, 0]], [80000])
page.selectItem((shirt, 2))
page.searchEntry.enterText('not a matching item')
page.searchEntry.commandFunc(None)
assert page.itemRows[0]['state'] == 'disabled'
assert page.itemRows[0]['text'] == PLocalizer.WardrobeNoMatches
assert page.selectedItem is None and page.equipButton['state'] == 'disabled'
page.searchEntry.enterText('  ' + page.getClothingLabel(shirt, 2).swapcase() + '  ')
page.searchEntry.commandFunc(None)
assert len(page.itemRows) == 1 and page.itemRows[0]['state'] == 'normal'
page.selectItem((shirt, 2))
page.searchEntry.commandFunc(None)
assert page.selectedItem == (shirt, 2)
page.clearSearch()
assert page.searchEntry.get() == '' and len(page.itemRows) == 2
base.messenger.send('press-wheel_down-%s' % page.itemRows[0].guiId)
assert page.itemFrame.verticalScroll['value'] == 0
page.setWardrobe([[shirt, color, 0] for color in range(10)], [80000])
rowWheel = 'press-wheel_down-%s' % page.itemRows[0].guiId
base.messenger.send(rowWheel)
assert page.itemFrame.verticalScroll['value'] > 0
base.messenger.send('press-wheel_up-%s' % page.itemRows[0].guiId)
assert page.itemFrame.verticalScroll['value'] == 0
page.refreshItems()
assert not page.isAccepting(rowWheel)
base.messenger.send('press-wheel_down-%s' % page.itemFrame.guiId)
assert page.itemFrame.verticalScroll['value'] > 0
page.itemFrame.verticalScroll['value'] = 1
assert page.itemFrame.verticalScroll['value'] == 1
page.selectSlot(ClothingGlobals.HAT)
assert page.itemFrame.verticalScroll['value'] == 0
page.selectSlot(ClothingGlobals.SHIRT)
page.itemFrame.verticalScroll['value'] = 1
page.setMode('trinkets')
assert page.itemFrame.verticalScroll['value'] == 0
page.setMode('garb')
page.selectSlot(ClothingGlobals.SHIRT)
page.itemFrame.verticalScroll['value'] = 1
page.searchEntry.enterText(page.getClothingLabel(shirt, 2))
page.searchEntry.commandFunc(None)
assert page.itemFrame.verticalScroll['value'] == 0
page.setMode('trinkets')
assert len(page.slotButtons) == 8
assert page.itemRows[0]['text'] == PLocalizer.WardrobeNoMatches
assert page.selectedItem is None
page.clearSearch()
assert '(Equipped)' not in page.itemRows[0]['text']
page.searchEntry.enterText('not a matching item')
page.searchEntry.commandFunc(None)
assert page.itemRows[0]['state'] == 'disabled'
page.searchEntry.enterText(page.getJewelryLabel(80000).swapcase())
page.searchEntry.commandFunc(None)
assert page.itemRows[0]['state'] == 'normal'
page.clearSearch()
page.selectItem(80000)
page.setWardrobe([[shirt, 2, 0]], [])
assert page.selectedItem is None and page.equipButton['state'] == 'disabled'
page.setWardrobe([[shirt, 2, 0]], [80000])
page.selectItem(80000)
page.equipSelected()
assert ('requestWardrobeJewelry', [0, 80000]) in base.localAvatar.updates
page.setMode('garb')
page.selectSlot(ClothingGlobals.SHIRT)
page.selectItem((shirt, 2))
page.equipSelected()
assert ('requestWardrobeClothing', [shirt, 2, ClothingGlobals.SHIRT]) in base.localAvatar.updates
page.setMode('tattoos')
assert len(page.slotButtons) == 4
assert base.localAvatar.updates[-1] == ('requestWardrobeTattoos', [])
assert page.itemRows[0]['state'] == 'disabled'
tattoo = next(uid for uid, item in TattooGlobals.tattoos.items() if item[0] == TattooGlobals.ZONE1)
page.setTattoos([tattoo])
assert len(page.itemRows) == 1 and page.itemRows[0]['state'] == 'normal'
assert '(Equipped)' not in page.itemRows[0]['text']
page.searchEntry.enterText('not a matching item')
page.searchEntry.commandFunc(None)
assert page.itemRows[0]['state'] == 'disabled'
page.searchEntry.enterText(TattooGlobals.tattoos[tattoo][3].swapcase())
page.searchEntry.commandFunc(None)
assert page.itemRows[0]['state'] == 'normal'
page.clearSearch()
page.selectItem(tattoo)
page.setTattoos([])
assert page.selectedItem is None and page.equipButton['state'] == 'disabled'
page.setTattoos([tattoo])
page.selectItem(tattoo)
page.equipSelected()
assert ('requestWardrobeTattoo', [TattooGlobals.ZONE1, tattoo]) in base.localAvatar.updates
base.localAvatar.style.getTattooChest = lambda: TattooGlobals.getTattooDNA('m', tattoo)
base.messenger.send('tattooUpdate')
assert '(Equipped)' in page.itemRows[0]['text']
page.removeSelected()
assert ('requestWardrobeTattoo', [TattooGlobals.ZONE1, -1]) in base.localAvatar.updates
page.destroy()
assert previewBuffers[-1].destroyed
for event in ('accessoriesUpdate', 'jewelryUpdate', 'tattooUpdate'):
    assert not page.isAccepting(event)
page.setWardrobe([[shirt, 2, 1]], [80000])
assert page.clothing == [(shirt, 2, 1)]
page.setTattoos([])
assert page.tattoos == []
base.destroy()
"""
    env = os.environ.copy()
    env['PYTHONPATH'] = str(root) + os.pathsep + env.get('PYTHONPATH', '')
    subprocess.run([sys.executable, '-c', script], cwd=root, env=env, check=True,
                   capture_output=True, text=True)


def test_real_scene_buffer_renders_preview_and_cleans_up():
    root = Path(__file__).resolve().parents[3]
    script = """
import builtins
import sys
from types import SimpleNamespace
from panda3d.core import CardMaker, loadPrcFileData, NodePath, PNMImage
loadPrcFileData('', 'window-type offscreen')
loadPrcFileData('', 'window-size 800 600')
loadPrcFileData('', 'force-parasite-buffer 0')
loadPrcFileData('', 'prefer-parasite-buffer 0')
loadPrcFileData('', 'audio-library-name null')
from direct.showbase.ShowBase import ShowBase
try:
    base = ShowBase()
except Exception as error:
    print('OFFSCREEN_UNAVAILABLE:', error)
    sys.exit(0)
if base.win is None:
    print('OFFSCREEN_UNAVAILABLE: Panda3D has no offscreen graphics window')
    base.destroy()
    sys.exit(0)

class Avatar:
    def __init__(self):
        self.style = SimpleNamespace(
            clothes=SimpleNamespace(hat=0, hatTexture=0, hatColor=0),
            getGender=lambda: 'm')
        self.updates = []
    def uniqueName(self, name): return name
    def sendUpdate(self, field, args): self.updates.append((field, args))
    def copyTo(self, parent):
        avatar = parent.attachNewNode('wardrobe-avatar')
        cardMaker = CardMaker('wardrobe-avatar-card')
        cardMaker.setFrame(-0.8, 0.8, 0, 2)
        card = avatar.attachNewNode(cardMaker.generate())
        card.setPos(0, 0, 2)
        card.setColor(0, 0.8, 0.1, 1)
        card.setTwoSided(True)
        card.setLightOff(1)
        return avatar

base.localAvatar = Avatar()
builtins.localAvatar = base.localAvatar
from pirates.piratesgui import ClothingPage as clothingPageModule
class PreviewOwner:
    def __init__(self, gender): self.gender = gender
    def createActor(self, style, mode, slot, item):
        return base.localAvatar.copyTo(NodePath('preview-parent'))
    def destroy(self): pass
clothingPageModule.WardrobePreview.WardrobePreview = PreviewOwner
clothingPageModule.WardrobePreview.deleteActor = lambda actor: actor.removeNode() if actor else None
from pirates.piratesgui.ClothingPage import ClothingPage
from pirates.makeapirate import ClothingGlobals
page = ClothingPage()
page.show()
hat = next(uid for uid, item in ClothingGlobals.UNIQUE_ID.items() if item[0] == ClothingGlobals.HAT)
page.setWardrobe([[hat, color, 0] for color in range(10)], [])
for _ in range(4): base.graphicsEngine.renderFrame()
firstRowPosition = page.itemRows[0].getPos(page)
base.messenger.send('press-wheel_down-%s' % page.itemRows[0].guiId)
for _ in range(4): base.graphicsEngine.renderFrame()
assert page.itemRows[0].getPos(page) != firstRowPosition
buffer = page.previewBuffer._SceneBuffer__buffer
assert page.previewBuffer.camera.node().getScene() == page.previewScene
assert buffer.getDisplayRegion(1).getCamera() == page.previewBuffer.camera
for _ in range(6):
    base.graphicsEngine.renderFrame()
image = PNMImage()
assert base.win.getScreenshot(image)
greenPixels = 0
for x in range(340, 460):
    for y in range(160, 400):
        pixel = image.getXel(x, y)
        if pixel[1] > pixel[0] * 1.5 and pixel[1] > pixel[2] * 1.5:
            greenPixels += 1
assert greenPixels > 100
for _ in range(3):
    page.zoomInButton.commandFunc(None)
for _ in range(6):
    base.graphicsEngine.renderFrame()
assert base.win.getScreenshot(image)
zoomedGreenPixels = 0
for x in range(340, 460):
    for y in range(160, 400):
        pixel = image.getXel(x, y)
        if pixel[1] > pixel[0] * 1.5 and pixel[1] > pixel[2] * 1.5:
            zoomedGreenPixels += 1
assert zoomedGreenPixels > greenPixels * 1.3
for _ in range(3):
    page.zoomOutButton.commandFunc(None)
page.rotateRightButton.commandFunc(None)
page.rotateRightButton.commandFunc(None)
for _ in range(6):
    base.graphicsEngine.renderFrame()
assert base.win.getScreenshot(image)
rotatedGreenPixels = 0
for x in range(340, 460):
    for y in range(160, 400):
        pixel = image.getXel(x, y)
        if pixel[1] > pixel[0] * 1.5 and pixel[1] > pixel[2] * 1.5:
            rotatedGreenPixels += 1
assert rotatedGreenPixels < greenPixels * 0.1
page.hide()
assert not buffer.isActive()
page.show()
assert buffer.isActive()
page.destroy()
assert page.previewBuffer is None and page.previewScene is None
base.destroy()
"""
    env = os.environ.copy()
    env['PYTHONPATH'] = str(root) + os.pathsep + env.get('PYTHONPATH', '')
    result = subprocess.run([sys.executable, '-c', script], cwd=root, env=env,
                            check=True, capture_output=True, text=True)
    if 'OFFSCREEN_UNAVAILABLE:' in result.stdout:
        pytest.skip(result.stdout.strip())
