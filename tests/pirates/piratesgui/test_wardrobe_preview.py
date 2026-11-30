import os
import subprocess
import sys
from pathlib import Path

import pytest


def test_real_wardrobe_try_on_and_cleanup():
    root = Path(__file__).resolve().parents[3]
    if not (root.parent / 'resources' / 'phase_2' / 'models' / 'char' / 'mp_2000.bam').is_file():
        pytest.skip('Local game resources are unavailable')
    script = r"""
import builtins, copy, gc, weakref
from types import SimpleNamespace
from unittest.mock import patch
from panda3d.core import AmbientLight, PNMImage, Vec4, loadPrcFileData
loadPrcFileData('', '''window-type offscreen
audio-library-name null
model-cache-dir
default-model-extension .bam
want-new-avatars #t
model-path ../resources
model-path ../resources/phase_2
model-path ../resources/phase_3
model-path ../resources/phase_4
model-path ../resources/phase_5
notify-level warning''')
from direct.showbase.ShowBase import ShowBase
try:
    base = ShowBase()
except Exception as error:
    print('OFFSCREEN_UNAVAILABLE:', error)
    raise SystemExit(0)
if base.win is None:
    print('OFFSCREEN_UNAVAILABLE: no graphics window')
    raise SystemExit(0)
builtins.yieldThread = lambda comment='': None
from pirates.pirate import HumanDNA, MasterHuman, Pirate
from pirates.makeapirate import ClothingGlobals, JewelryGlobals, TattooGlobals
from pirates.piratesgui.ClothingPage import ClothingPage
from pirates.piratesgui import WardrobePreview
from pirates.map.SceneBuffer import SceneBuffer
from otp.avatar import Avatar
from otp.otpbase import OTPGlobals

base.setBackgroundColor(.06, .07, .10, 1)
light = AmbientLight('live-test-light')
light.setColor(Vec4(1, 1, 1, 1))
base.render.setLight(base.render.attachNewNode(light))
base.camera.setPos(0, 14, 4)
base.camera.lookAt(0, 0, 3)
base.camLens.setFov(40)

def master(gender):
    obj = MasterHuman.MasterHuman()
    obj.billboardNode.removeNode()
    obj.style = HumanDNA.HumanDNA(gender)
    obj.generateHuman(gender)
    obj.ignoreAll()
    return obj

def image(page):
    for _ in range(5): base.graphicsEngine.renderFrame()
    result = PNMImage()
    assert page.previewBuffer._SceneBuffer__buffer.getScreenshot(result)
    return result

def changed(a, b):
    assert (a.getXSize(), a.getYSize()) == (b.getXSize(), b.getYSize())
    return sum(a.getXel(x, y) != b.getXel(x, y)
               for y in range(a.getYSize()) for x in range(a.getXSize()))

for gender, shirt, other, jewelry in [('m', 10000, 10001, 20006),
                                       ('f', 90004, 90005, 100006)]:
    shared = master(gender)
    masters = [None, None]
    masters[0 if gender == 'm' else 1] = shared
    base.cr = SimpleNamespace(human=masters)
    live = Pirate.Pirate()
    live.setDNAString(HumanDNA.HumanDNA(gender))
    live.generateHuman(gender, masters)
    live.reparentTo(base.render)
    live.useLOD(2000)
    shared.reparentTo(base.render)
    shared.useLOD(2000)
    def world_photo(actor):
        live.hide(); shared.hide()
        actor.show()
        for _ in range(5): base.graphicsEngine.renderFrame()
        result = PNMImage()
        assert base.win.getScreenshot(result)
        return result
    live_image = world_photo(live)
    shared_image = world_photo(shared)
    live.hide(); shared.hide()
    updates = []
    live.uniqueName = lambda name: name
    live.sendUpdate = lambda field, args: updates.append((field, args))
    base.localAvatar = builtins.localAvatar = live
    original = live.style.makeNetString()
    shared_style, shared_dna = shared.style, shared.model.dna
    shared_original = shared.style.makeNetString()
    page = ClothingPage()
    page.listenAppearanceUpdates(live)
    before_windows = base.graphicsEngine.getNumWindows()
    original_buffer = SceneBuffer._SceneBuffer__createBuffer
    def fail_buffer(obj):
        original_buffer(obj)
        raise RuntimeError('injected buffer failure')
    with patch.object(SceneBuffer, '_SceneBuffer__createBuffer', fail_buffer):
        page.show()
    assert page.previewError and page.previewScene is None and page.previewBuffer is None
    assert base.graphicsEngine.getNumWindows() == before_windows
    page.show()
    assert page.previewModel and not page.previewError
    assert page.previewOwner.master is not shared
    page.setWardrobe([[shirt, 12, 0], [other, 1, 0]], [jewelry])
    page.setTattoos([30001])
    page.selectSlot(ClothingGlobals.SHIRT)
    base_image = image(page)
    updates.clear()
    page.selectItem((shirt, 12))
    cloth_image = image(page)
    data = ClothingGlobals.getItemById(shirt)
    assert (page.previewModel.style.clothes.shirt, page.previewModel.style.clothes.shirtTexture,
            page.previewModel.style.clothes.shirtColor) == (data[1], data[2], 12)
    assert changed(base_image, cloth_image) > 10
    page.selectItem((other, 1))
    assert page.previewModel.style.clothes.shirtTexture == ClothingGlobals.getItemById(other)[2]
    page.setWardrobe([[shirt, 12, 0], [other, 1, 0]], [jewelry])
    assert page.selectedItem == (other, 1)
    page.setWardrobe([[shirt, 12, 0]], [jewelry])
    assert page.selectedItem is None
    assert page.previewModel.style.makeNetString() == original
    page.selectItem((other, 1))
    assert page.selectedItem is None and page.previewModel.style.makeNetString() == original
    page.setWardrobe([[shirt, 12, 0], [other, 1, 0]], [jewelry])
    interrupted = []
    def switch_during_generation(comment=''):
        if not interrupted:
            interrupted.append(True)
            page.selectItem((other, 1))
    builtins.yieldThread = switch_during_generation
    try:
        page.selectItem((shirt, 12))
    finally:
        builtins.yieldThread = lambda comment='': None
    assert interrupted and page.selectedItem == (other, 1)
    assert page.previewModel.style.clothes.shirtTexture == ClothingGlobals.getItemById(other)[2]
    assert not updates
    page.applySearch('no matching item exists')
    assert page.selectedItem is None and page.previewModel.style.makeNetString() == original
    page.clearSearch()
    page.selectItem((shirt, 12))
    with patch.object(Pirate.Pirate, 'copyHuman', side_effect=RuntimeError('injected')):
        page.selectItem((other, 1))
    assert page.previewError and page.previewModel is None and page.previewOwner is None
    assert 'unavailable' in page.status['text'].lower()
    page.refreshPreview()
    assert not page.previewError and page.previewModel is not None
    with patch.object(Pirate.Pirate, 'copyHuman', side_effect=ValueError('unexpected')):
        try:
            page.selectItem((shirt, 12))
        except ValueError as error:
            assert str(error) == 'unexpected'
        else:
            raise AssertionError('unexpected preview error was suppressed')
    assert page.previewModel is None and page.previewOwner is None
    page.refreshPreview()
    assert not page.previewError and page.previewModel is not None
    page.selectItem((shirt, 12))
    if gender == 'm':
        updates.clear()
        page.removeSelected()
        assert page.selectedItem is None and page.previewModel.style.makeNetString() == original
        assert ('requestWardrobeClothing', [0, 0, ClothingGlobals.SHIRT]) in updates
        page.selectItem((shirt, 12))
    saved_style = copy.deepcopy(live.style)
    live.setDNAString(live.style)
    live.style.setClothesPant(2, 0)
    base.messenger.send('accessoriesUpdate')
    assert page.selectedItem == (shirt, 12) and page.previewModel.style.clothes.pant == 2
    live.setDNAString(saved_style)
    base.messenger.send('accessoriesUpdate')
    assert page.previewModel.style.clothes.pant == saved_style.clothes.pant
    page.rotatePreview(45)
    page.zoomPreview(2)
    heading, distance = page.previewHeading, page.previewBuffer.camera.getY()
    hidden_actor = weakref.ref(page.previewModel)
    page.hide()
    page.show()
    gc.collect()
    assert hidden_actor() is None
    assert page.selectedItem == (shirt, 12)
    assert page.previewModel.getH() % 360 == heading and page.previewBuffer.camera.getY() == distance
    page.rotatePreview(-45)
    page.setMode('trinkets')
    page.selectSlot(JewelryGlobals.LEAR)
    page.previewBuffer.camera.setPos(0, 4, 5.5)
    page.previewBuffer.camera.lookAt(0, 0, 5.5)
    before = image(page)
    updates.clear()
    page.selectItem(jewelry)
    jewel_image = image(page)
    jewel = JewelryGlobals.jewelry_id[jewelry]
    assert page.previewModel.style.getJewelryZone1() == [jewel[0], jewel[4], jewel[5]]
    assert changed(before, jewel_image) > 0
    assert not updates
    page.removeSelected()
    assert page.selectedItem is None and page.previewModel.style.makeNetString() == original
    assert ('requestWardrobeJewelry', [JewelryGlobals.LEAR, -1]) in updates
    page.setMode('tattoos')
    page.selectSlot(TattooGlobals.ZONE4)
    page.previewBuffer.camera.setPos(0, 4, 5.5)
    page.previewBuffer.camera.lookAt(0, 0, 5.5)
    before = image(page)
    updates.clear()
    page.selectItem(30001)
    assert page.previewModel.style.getTattooZone4() == TattooGlobals.getTattooDNA(gender, 30001)
    assert changed(before, image(page)) > 0
    assert not updates
    assert live.style.makeNetString() == original
    assert shared.style is shared_style and shared.model.dna is shared_dna
    assert shared.style.makeNetString() == shared_original and base.cr.human is masters
    page.removeSelected()
    assert page.selectedItem is None and page.previewModel.style.makeNetString() == original
    assert ('requestWardrobeTattoo', [TattooGlobals.ZONE4, -1]) in updates
    page.selectItem(30001)
    preview_ref = weakref.ref(page.previewModel)
    private_ref = weakref.ref(page.previewOwner.master)
    page.destroy()
    for _ in range(5): taskMgr.step()
    gc.collect()
    assert preview_ref() is None and private_ref() is None
    assert live.style.makeNetString() == original and shared.style.makeNetString() == shared_original
    assert changed(live_image, world_photo(live)) == 0
    assert changed(shared_image, world_photo(shared)) == 0
    live.hide(); shared.hide()

    page = ClothingPage()
    page.listenAppearanceUpdates(live)
    page.show()
    page.setWardrobe([[shirt, 12, 0]], [jewelry])
    page.selectSlot(ClothingGlobals.SHIRT)
    old_ref = weakref.ref(page.previewModel)
    private_ref = weakref.ref(page.previewOwner.master)
    staged = []
    original_load = Pirate.Pirate.loadHuman
    def record_load(obj, template):
        staged.append(weakref.ref(obj))
        return original_load(obj, template)
    def destroy_during_generation(comment=''):
        if not page.destroyed:
            page.destroy()
    builtins.yieldThread = destroy_during_generation
    try:
        with patch.object(Pirate.Pirate, 'loadHuman', record_load):
            page.selectItem((shirt, 12))
    finally:
        builtins.yieldThread = lambda comment='': None
    assert page.destroyed and page.previewModel is None and page.previewOwner is None
    for _ in range(5): taskMgr.step()
    gc.collect()
    assert staged and staged[0]() is None and old_ref() is None and private_ref() is None
    assert live.style.makeNetString() == original and shared.style.makeNetString() == shared_original
    assert changed(live_image, world_photo(live)) == 0
    assert changed(shared_image, world_photo(shared)) == 0
    live.cleanupHuman(); live.nametag.setAvatar(None); live.delete()
    shared.cleanupHuman(); shared.nametag.setAvatar(None); shared.delete()
    print(gender, 'try-on and cleanup PASS')

base.cr = SimpleNamespace(human=[None, None])
for cls in (MasterHuman.MasterHuman, Pirate.Pirate):
    refs = []
    def fail_init(obj, *args):
        refs.append(weakref.ref(obj))
        raise RuntimeError('injected constructor failure')
    try:
        with patch.object(cls, 'setFont', fail_init):
            WardrobePreview._allocateHuman(cls)
    except RuntimeError:
        pass
    else:
        raise AssertionError('constructor failure not propagated')
    for _ in range(5): taskMgr.step()
    gc.collect()
    assert refs[0]() is None

    refs = []
    original_init = Avatar.Avatar.__init__
    def fail_avatar_init(obj, other=None):
        refs.append(weakref.ref(obj))
        with patch.object(OTPGlobals, 'getInterfaceFont', side_effect=RuntimeError('font failure')):
            original_init(obj, other)
    try:
        with patch.object(Avatar.Avatar, '__init__', fail_avatar_init):
            WardrobePreview._allocateHuman(cls)
    except RuntimeError:
        pass
    else:
        raise AssertionError('avatar constructor failure not propagated')
    for _ in range(5): taskMgr.step()
    gc.collect()
    assert refs[0]() is None

refs = []
def fail_master(obj, *args):
    refs.append(weakref.ref(obj))
    raise RuntimeError('injected master generation failure')
try:
    with patch.object(MasterHuman.MasterHuman, 'showLOD', fail_master):
        WardrobePreview.WardrobePreview('m')
except RuntimeError:
    pass
else:
    raise AssertionError('master failure not propagated')
for _ in range(5): taskMgr.step()
gc.collect()
assert refs[0]() is None

owner = WardrobePreview.WardrobePreview('m')
refs = []
def fail_actor(obj, *args):
    refs.append(weakref.ref(obj))
    raise RuntimeError('injected actor generation failure')
try:
    with patch.object(Pirate.Pirate, 'copyHuman', fail_actor):
        owner.createActor(HumanDNA.HumanDNA('m'), 'garb', ClothingGlobals.HAT, None)
except RuntimeError:
    pass
else:
    raise AssertionError('actor failure not propagated')
owner.destroy(); del owner
for _ in range(5): taskMgr.step()
gc.collect()
assert refs[0]() is None
print('partial initialization cleanup PASS')
base.destroy()
"""
    env = os.environ.copy()
    env['PYTHONPATH'] = str(root) + os.pathsep + env.get('PYTHONPATH', '')
    env['PYTHONDONTWRITEBYTECODE'] = '1'
    result = subprocess.run([sys.executable, '-c', script], cwd=root, env=env,
                            capture_output=True, text=True)
    if 'OFFSCREEN_UNAVAILABLE:' in result.stdout:
        pytest.skip(result.stdout.strip())
    assert result.returncode == 0, result.stdout + result.stderr
