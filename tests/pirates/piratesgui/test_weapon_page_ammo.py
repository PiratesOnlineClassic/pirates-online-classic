import builtins
import os
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

import pytest
from panda3d.core import TextNode

from tests.pirates.pirate.test_player_pirate_ai import makePlayer  # noqa: F401
from pirates.uberdog.DistributedInventoryBase import DistributedInventoryBase
from pirates.uberdog.UberDogGlobals import InventoryType

with patch.object(builtins.loader, 'loadModel', Mock()), \
        patch.object(builtins.loader, 'loadFont', Mock(return_value=TextNode.getDefaultFont())):
    from pirates.pirate import LocalPirate  # noqa: F401
    from pirates.piratesgui.WeaponPage import WeaponPage


class Inventory:
    def __init__(self):
        self.stacks = {
            InventoryType.PistolVenomShot: 2,
            InventoryType.AmmoVenomShot: 12,
            InventoryType.AmmoGrapeShot: 4,
            InventoryType.Potion1: 2,
        }
        self.limits = {InventoryType.AmmoVenomShot: 100, InventoryType.AmmoGrapeShot: 50}

    def isReady(self):
        return True

    def getDoId(self):
        return 42

    def getStackQuantity(self, item):
        return self.stacks.get(item, 0)

    def getStackLimit(self, item):
        return self.limits.get(item, 0)


def test_ammo_inventory_displays_owned_and_learned_finite_stock():
    inventory = Inventory()
    rows = WeaponPage.getAmmoStocks(inventory)

    assert (InventoryType.PistolRep, InventoryType.AmmoVenomShot, 12, 100) in rows
    assert (InventoryType.CannonRep, InventoryType.AmmoGrapeShot, 4, 50) in rows
    assert all(row[1] not in (InventoryType.Potion1, InventoryType.AmmoLeadShot,
                              InventoryType.AmmoRoundShot) for row in rows)

    inventory.stacks[InventoryType.AmmoVenomShot] = 0
    assert (InventoryType.PistolRep, InventoryType.AmmoVenomShot, 0, 100) in WeaponPage.getAmmoStocks(inventory)
    inventory.stacks[InventoryType.AmmoGrenadeLandMine] = 3
    inventory.limits[InventoryType.AmmoGrenadeLandMine] = 25
    assert (InventoryType.GrenadeRep, InventoryType.AmmoGrenadeLandMine, 3, 25) in WeaponPage.getAmmoStocks(inventory)


def test_ammo_panel_refreshes_and_unsubscribes(monkeypatch):
    inventory = Inventory()
    avatar = SimpleNamespace(getInventory=lambda: inventory)
    monkeypatch.setattr(builtins, 'localAvatar', avatar, raising=False)
    page = WeaponPage()
    page.show()
    page.ammoButton.commandFunc(None)
    assert len(page.ammoRows) == 2
    assert any('12 / 100' in row['text'] for row in page.ammoRows)

    inventory.stacks[InventoryType.AmmoVenomShot] = 5
    inventory.limits[InventoryType.AmmoVenomShot] = 150
    builtins.messenger.send('inventoryLimit-42-%s' % InventoryType.AmmoVenomShot, [150])
    assert any('5 / 150' in row['text'] for row in page.ammoRows)
    inventory.stacks[InventoryType.AmmoVenomShot] = 3
    builtins.messenger.send('inventoryQuantity-42-%s' % InventoryType.AmmoVenomShot, [3])
    assert any('3 / 150' in row['text'] for row in page.ammoRows)

    page.hide()
    assert not page.ammoOpen
    assert not page.isAccepting('inventoryChanged-42')
    assert not page.isAccepting('inventoryLimit-42-%s' % InventoryType.AmmoVenomShot)
    page.destroy()


def test_ammo_panel_refreshes_after_bulk_stock_and_limit_removal(monkeypatch):
    inventory = DistributedInventoryBase(None)
    inventory.doId = 42
    inventory.getDoId = lambda: 42
    inventory.isReady = lambda: True
    inventory.setStacks([
        [InventoryType.PistolVenomShot, 2],
        [InventoryType.AmmoVenomShot, 12]])
    inventory.setStackLimits([[InventoryType.AmmoVenomShot, 100]])
    monkeypatch.setattr(builtins, 'localAvatar',
                        SimpleNamespace(getInventory=lambda: inventory), raising=False)
    page = WeaponPage()
    try:
        page.openAmmo()
        assert any('12 / 100' in row['text'] for row in page.ammoRows)
        inventory.setStackLimits([])
        assert any('12 / 0' in row['text'] for row in page.ammoRows)
        inventory.setStacks([])
        assert page.ammoRows[0]['text'] == 'No ammunition or learned ammunition skills.'
    finally:
        page.destroy()


def test_ammo_panel_tracks_inventory_replacement(monkeypatch):
    first = Inventory()
    second = Inventory()
    second.getDoId = lambda: 43
    avatar = SimpleNamespace(getInventory=Mock(return_value=first))
    monkeypatch.setattr(builtins, 'localAvatar', avatar, raising=False)
    page = WeaponPage()
    page.openAmmo()
    avatar.getInventory.return_value = second
    page.refreshAmmo()
    assert not page.isAccepting('inventoryChanged-42')
    assert page.isAccepting('inventoryChanged-43')
    avatar.getInventory.return_value = None
    page.refreshList()
    assert not page.isAccepting('inventoryChanged-43')
    assert len(page.ammoRows) == 1
    page.destroy()


def test_ammo_panel_finishes_loading_on_inventory_ready_event(monkeypatch):
    inventory = Inventory()
    inventory.ready = False
    inventory.isReady = lambda: inventory.ready
    inventory.getConsumables = lambda: {}
    avatar = SimpleNamespace(getInventory=lambda: inventory, equippedWeapons=[])
    monkeypatch.setattr(builtins, 'localAvatar', avatar, raising=False)
    page = WeaponPage()
    with patch('pirates.piratesgui.WeaponPage.WeaponPanel.WeaponPanel'), \
            patch('pirates.piratesgui.WeaponPage.SkillButton'):
        page.openAmmo()
        assert page.ammoRows[0]['text'] == 'Loading ammunition...'
        # DistributedInventoryBase sends this event before setting isReady().
        builtins.messenger.send('inventoryReady-42', [inventory])
        inventory.ready = True
        assert any('12 / 100' in row['text'] for row in page.ammoRows)
    page.destroy()


def test_old_inventory_ready_event_does_not_restore_stale_panels(monkeypatch):
    first = Inventory()
    first.isReady = lambda: False
    second = Inventory()
    second.getDoId = lambda: 43
    avatar = SimpleNamespace(getInventory=Mock(return_value=first))
    monkeypatch.setattr(builtins, 'localAvatar', avatar, raising=False)
    page = WeaponPage()
    page.rePanel = Mock(side_effect=lambda inventory: page.refreshAmmo())
    page.openAmmo()
    avatar.getInventory.return_value = second
    builtins.messenger.send('inventoryReady-42', [first])
    page.rePanel.assert_called_once_with(second)
    assert page.isAccepting('inventoryChanged-43')
    assert not page.isAccepting('inventoryChanged-42')
    page.destroy()


def test_refresh_and_destroy_cancel_pending_inventory_ready(monkeypatch):
    first = Inventory()
    first.isReady = lambda: False
    second = Inventory()
    second.getDoId = lambda: 43
    second.isReady = lambda: False
    avatar = SimpleNamespace(getInventory=Mock(return_value=first))
    monkeypatch.setattr(builtins, 'localAvatar', avatar, raising=False)
    page = WeaponPage()
    weapon, tonic = Mock(), Mock()
    page.weaponPanels[1] = weapon
    page.tonicButtons[2] = tonic
    page.openAmmo()
    assert not page.weaponPanels and not page.tonicButtons
    weapon.destroy.assert_called_once()
    tonic.destroy.assert_called_once()
    assert page.isAccepting('inventoryReady-42')
    avatar.getInventory.return_value = second
    page.refreshList()
    assert not page.isAccepting('inventoryReady-42')
    assert page.isAccepting('inventoryReady-43')
    page.destroy()
    assert not page.isAccepting('inventoryReady-43')


def test_ammo_panel_renders_and_scrolls_offscreen():
    root = Path(__file__).resolve().parents[3]
    script = """
import builtins
import sys
from types import SimpleNamespace
from unittest.mock import Mock, patch
from panda3d.core import PNMImage, TextNode, loadPrcFileData
loadPrcFileData('', 'window-type offscreen')
loadPrcFileData('', 'window-size 800 600')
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
from tests.pirates.pirate.test_player_pirate_ai import makePlayer
with patch.object(builtins.loader, 'loadModel', Mock()), \\
        patch.object(builtins.loader, 'loadFont', Mock(return_value=TextNode.getDefaultFont())):
    from pirates.pirate import LocalPirate
    from pirates.piratesgui.WeaponPage import WeaponPage
class Inventory:
    def isReady(self): return True
    def getDoId(self): return 42
    def getStackQuantity(self, item): return 2
    def getStackLimit(self, item): return 100
builtins.localAvatar = SimpleNamespace(getInventory=lambda: Inventory())
page = WeaponPage()
page.show()
for _ in range(4): base.graphicsEngine.renderFrame()
before = PNMImage()
assert base.win.getScreenshot(before)
page.ammoButton.commandFunc(None)
for _ in range(4): base.graphicsEngine.renderFrame()
after = PNMImage()
assert base.win.getScreenshot(after)
changed = sum(before.getXel(x, y) != after.getXel(x, y)
              for x in range(200, 600, 4) for y in range(50, 550, 4))
assert changed > 200, changed
assert len(page.ammoRows) > 16
assert not page.ammoList.verticalScroll.isHidden()
page.scrollAmmo(0.5)
assert page.ammoList.verticalScroll['value'] > 0
page.destroy()
base.destroy()
"""
    env = os.environ.copy()
    env['PYTHONPATH'] = str(root) + os.pathsep + env.get('PYTHONPATH', '')
    result = subprocess.run([sys.executable, '-c', script], cwd=root, env=env,
                            check=True, capture_output=True, text=True)
    if 'OFFSCREEN_UNAVAILABLE:' in result.stdout:
        pytest.skip(result.stdout.strip())
