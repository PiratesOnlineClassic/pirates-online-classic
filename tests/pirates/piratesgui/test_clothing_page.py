import builtins
import os
import subprocess
import sys
from types import SimpleNamespace
from pathlib import Path

import pytest

from pirates.makeapirate import ClothingGlobals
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
    owned = [0, 10000, 80000, 90004, 150001]

    assert ClothingPage.filterJewelry(owned, 0) == [0, 80000]
    assert ClothingPage.filterJewelry(owned, 1) == [10000, 90004]
    assert ClothingPage.filterJewelry(owned, 7) == [150001]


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

class Avatar:
    def __init__(self):
        self.style = Style()
        self.updates = []
    def uniqueName(self, name): return name
    def sendUpdate(self, field, args): self.updates.append((field, args))
    def copyTo(self, parent): return parent.attachNewNode('avatar-preview')

base.localAvatar = Avatar()
builtins.localAvatar = base.localAvatar
from pirates.makeapirate import ClothingGlobals
from panda3d.core import Camera, Texture
from pirates.piratesgui import ClothingPage as clothingPageModule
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
page.show()
assert base.localAvatar.updates == [('requestWardrobe', [])]
assert page.previewModel is not None and previewBuffers[-1].enabled
assert page.previewBuffer.camera.node().getScene() == page.previewScene
page.hide()
assert not previewBuffers[-1].enabled
shirt = next(uid for uid, item in ClothingGlobals.UNIQUE_ID.items() if item[0] == ClothingGlobals.SHIRT)
page.setWardrobe([[shirt, 2, 0]], [80000])
assert page.wardrobeLoaded
page.selectSlot(ClothingGlobals.SHIRT)
assert len(page.itemRows) == 1 and page.itemRows[0]['state'] == 'normal'
page.setMode('trinkets')
assert len(page.slotButtons) == 8
assert '(Equipped)' not in page.itemRows[0]['text']
page.selectItem(80000)
page.equipSelected()
assert ('requestWardrobeJewelry', [0, 80000]) in base.localAvatar.updates
page.setMode('garb')
page.selectSlot(ClothingGlobals.SHIRT)
page.selectItem((shirt, 2))
page.equipSelected()
assert ('requestWardrobeClothing', [shirt, 2, ClothingGlobals.SHIRT]) in base.localAvatar.updates
page.destroy()
assert previewBuffers[-1].destroyed
page.setWardrobe([[shirt, 2, 1]], [80000])
assert page.clothing == [(shirt, 2, 1)]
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
from panda3d.core import CardMaker, loadPrcFileData, PNMImage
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
from pirates.piratesgui.ClothingPage import ClothingPage
page = ClothingPage()
page.show()
buffer = page.previewBuffer._SceneBuffer__buffer
assert page.previewBuffer.camera.node().getScene() == page.previewScene
assert buffer.getDisplayRegion(1).getCamera() == page.previewBuffer.camera
for _ in range(6):
    base.graphicsEngine.renderFrame()
image = PNMImage()
assert base.win.getScreenshot(image)
greenPixels = 0
for x in range(320, 480):
    for y in range(160, 400):
        pixel = image.getXel(x, y)
        if pixel[1] > pixel[0] * 1.5 and pixel[1] > pixel[2] * 1.5:
            greenPixels += 1
assert greenPixels > 100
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
