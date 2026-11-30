import builtins
from types import MethodType, SimpleNamespace
from unittest.mock import MagicMock, Mock, patch

from direct.showbase.DirectObject import DirectObject
from panda3d.core import TextNode
from tests.pirates.pirate.test_player_pirate_ai import makePlayer  # noqa: F401

with patch.object(builtins.loader, 'loadModel', Mock()), \
        patch.object(builtins.loader, 'loadFont', Mock(return_value=TextNode.getDefaultFont())):
    from pirates.pirate.LocalPirate import LocalPirate
    from pirates.pirate.DistributedPlayerPirate import DistributedPlayerPirate
    from pirates.piratesgui.GuiManager import GuiManager
    from pirates.piratesgui.WeaponPage import WeaponPage
from pirates.piratesgui import SkillPage as skill_page_module
from pirates.piratesgui.SkillButton import SkillButton
from pirates.uberdog.UberDogGlobals import InventoryType


def test_local_pirate_registers_wardrobe_events_after_avatar_creation(monkeypatch):
    clothingPage = SimpleNamespace(listenAppearanceUpdates=Mock())
    avatar = SimpleNamespace(guiMgr=SimpleNamespace(clothingPage=clothingPage))
    monkeypatch.setattr(builtins, 'localAvatar', None, raising=False)
    monkeypatch.setattr(builtins.base, 'localAvatar', None, raising=False)

    def listen(owner):
        assert owner is avatar
        assert builtins.localAvatar is avatar
        assert builtins.base.localAvatar is avatar

    clothingPage.listenAppearanceUpdates.side_effect = listen
    with patch.object(DistributedPlayerPirate, 'generate') as generate:
        generate.side_effect = lambda owner: clothingPage.listenAppearanceUpdates.assert_called_once_with(owner)
        LocalPirate.generate(avatar)
        clothingPage.listenAppearanceUpdates.assert_called_once_with(avatar)
        generate.assert_called_once_with(avatar)


def test_existing_skill_button_updates_its_rank():
    skill = InventoryType.CutlassSweep
    button = MagicMock()
    button.skillRank = 1
    helpFrame = button.helpFrame
    button.setSkillRank = MethodType(SkillButton.setSkillRank, button)
    page = SimpleNamespace(skillFrames={skill: button})

    skill_page_module.SkillPage.createFrame(page, skill, 4)

    assert button.skillRank == 3
    helpFrame.destroy.assert_called_once()
    button.showDetails.assert_called_once_with(None)


def test_skill_rank_zero_hides_previous_upgrade_dots(monkeypatch):
    skill = InventoryType.CutlassSweep
    quantities = {skill: 1}
    inventory = SimpleNamespace(
        getReputation=lambda category: 0,
        getStackQuantity=lambda item: quantities.get(item, 0))
    avatar = SimpleNamespace(getInventory=lambda: inventory, getDoId=lambda: 1)
    monkeypatch.setattr(builtins, 'localAvatar', avatar, raising=False)
    monkeypatch.setattr(builtins.base, 'localAvatar', avatar, raising=False)
    rings = {index: Mock() for index in range(10)}
    page = SimpleNamespace(
        tabBar=Mock(), lastUserSelectedTab=None, skillFrames={skill: Mock()},
        dots={skill: rings}, repMeter=Mock(), unspent={}, EXCLUDED_SKILLS=[],
        MAX_UPGRADE_DOTS=5, dataChanged=True, setRep=Mock(),
        getUnspent=lambda: InventoryType.UnspentCutlass,
        createFrame=Mock())
    page.makeDots = MethodType(skill_page_module.SkillPage.makeDots, page)
    page.hideDots = MethodType(skill_page_module.SkillPage.hideDots, page)
    with patch.object(skill_page_module.RadialMenu, 'ComboSkills', return_value=[skill]), \
            patch.object(skill_page_module.RadialMenu, 'ActiveSkills', return_value=[]), \
            patch.object(skill_page_module.RadialMenu, 'PassiveSkills', return_value=[]), \
            patch.object(skill_page_module.Freebooter, 'getPaidStatus', return_value=True):
        skill_page_module.SkillPage.update(page, InventoryType.CutlassRep)
        assert page.createFrame.call_args.args[1] == 1
        for dot in rings.values():
            dot.hide.assert_called_once()
        quantities[skill] = 3
        skill_page_module.SkillPage.update(page, InventoryType.CutlassRep)
        assert page.createFrame.call_args.args[1] == 3
        for index in range(5):
            rings[index].show.assert_called_once()
        for index in (5, 6):
            rings[index].show.assert_called_once()


def test_skill_spend_waits_for_inventory_updates(monkeypatch):
    skill = InventoryType.CutlassSweep
    inventory = SimpleNamespace(
        getStackQuantity=lambda item: {skill: 2, InventoryType.UnspentCutlass: 1}.get(item, 0),
        getStackLimit=Mock(return_value=6))
    avatar = SimpleNamespace(
        getInventory=lambda: inventory, getDoId=lambda: 1,
        style=SimpleNamespace(tutorial=1000), spendSkillPoint=Mock())
    monkeypatch.setattr(builtins, 'localAvatar', avatar, raising=False)
    monkeypatch.setattr(builtins.base, 'localAvatar', avatar, raising=False)
    button = Mock()
    page = SimpleNamespace(
        currentRep=InventoryType.CutlassRep, skillFrames={skill: button},
        getUnspent=lambda: InventoryType.UnspentCutlass, _SkillPage__handleFreeDialog=Mock())

    with patch.object(skill_page_module.Freebooter, 'getPaidStatus', return_value=True):
        skill_page_module.SkillPage.addPoint(page, skill)

    avatar.spendSkillPoint.assert_called_once_with(skill)
    button.setSkillRank.assert_not_called()


def test_grenade_skill_inventory_events_refresh_the_gui():
    avatar = DirectObject()
    avatar.getInventoryId = lambda: 42
    avatar.guiMgr = SimpleNamespace(
        updateSkillUnlock=Mock(return_value=None),
        updateSkillAmmo=Mock(),
        weaponPage=SimpleNamespace(getAmmoSkills=lambda: []))
    try:
        LocalPirate.listenSkillUpdates(avatar)
        for skill in (InventoryType.begin_WeaponSkillGrenade,
                      InventoryType.end_WeaponSkillGrenade - 1):
            builtins.messenger.send('inventoryQuantity-42-%s' % skill, [2])
            avatar.guiMgr.updateSkillUnlock.assert_called_with(skill, 2)
        assert avatar.guiMgr.updateSkillUnlock.call_count == 2
    finally:
        avatar.ignoreAll()


def test_ammunition_events_refresh_visible_skill_page_and_stop_on_cleanup():
    avatar = DirectObject()
    avatar.getInventoryId = lambda: 42
    skillPage = SimpleNamespace(isHidden=Mock(return_value=False), getRep=lambda: InventoryType.PistolRep,
                                update=Mock())
    gui = SimpleNamespace(
        skillPage=skillPage, updateSkillUnlock=Mock(),
        weaponPage=SimpleNamespace(getAmmoSkills=lambda: [
            (InventoryType.PistolVenomShot, InventoryType.AmmoVenomShot),
            (InventoryType.PistolVenomShot, InventoryType.AmmoVenomShot)]))
    gui.updateSkillAmmo = MethodType(GuiManager.updateSkillAmmo, gui)
    avatar.guiMgr = gui
    try:
        LocalPirate.listenSkillUpdates(avatar)
        event = 'inventoryQuantity-42-%s' % InventoryType.AmmoVenomShot
        builtins.messenger.send(event, [4])
        skillPage.update.assert_called_once_with(InventoryType.PistolRep)

        skillPage.isHidden.return_value = True
        builtins.messenger.send(event, [3])
        skillPage.update.assert_called_once()
        skillPage.isHidden.return_value = False
        skill_page_module.SkillPage.slideOpenPrecall(skillPage)
        assert skillPage.update.call_count == 2
    finally:
        avatar.ignoreAll()
    builtins.messenger.send(event, [2])
    assert skillPage.update.call_count == 2


def test_ammunition_event_updates_visible_skill_quantity(monkeypatch):
    skill = InventoryType.PistolVenomShot
    ammoId = InventoryType.AmmoVenomShot
    quantities = {skill: 2, ammoId: 7}
    inventory = SimpleNamespace(
        getReputation=lambda category: 0,
        getStackQuantity=lambda item: quantities.get(item, 0))
    avatar = DirectObject()
    avatar.getInventoryId = lambda: 42
    avatar.getInventory = lambda: inventory
    avatar.getDoId = lambda: 1
    monkeypatch.setattr(builtins, 'localAvatar', avatar, raising=False)
    monkeypatch.setattr(builtins.base, 'localAvatar', avatar, raising=False)
    button = MagicMock()
    page = SimpleNamespace(
        isHidden=lambda: False, getRep=lambda: InventoryType.PistolRep,
        tabBar=Mock(), lastUserSelectedTab=None, skillFrames={skill: button},
        repMeter=Mock(), unspent={}, EXCLUDED_SKILLS=[], dataChanged=True,
        setRep=Mock(), getUnspent=lambda: InventoryType.UnspentPistol,
        createFrame=Mock(), makeDots=Mock(), hideDots=Mock())
    page.update = MethodType(skill_page_module.SkillPage.update, page)
    page.getAmmo = MethodType(skill_page_module.SkillPage.getAmmo, page)
    page.ringOffset = MethodType(skill_page_module.SkillPage.ringOffset, page)
    gui = SimpleNamespace(skillPage=page, updateSkillUnlock=Mock(), weaponPage=WeaponPage)
    gui.updateSkillAmmo = MethodType(GuiManager.updateSkillAmmo, gui)
    avatar.guiMgr = gui
    try:
        LocalPirate.listenSkillUpdates(avatar)
        with patch.object(skill_page_module.RadialMenu, 'ComboSkills', return_value=[]), \
                patch.object(skill_page_module.RadialMenu, 'ActiveSkills', return_value=[skill]), \
                patch.object(skill_page_module.RadialMenu, 'PassiveSkills', return_value=[]), \
                patch.object(skill_page_module.Freebooter, 'getPaidStatus', return_value=True):
            builtins.messenger.send('inventoryQuantity-42-%s' % ammoId, [7])
            button.updateQuantity.assert_called_with(7)
            quantities[ammoId] = 0
            builtins.messenger.send('inventoryQuantity-42-%s' % ammoId, [0])
            button.updateQuantity.assert_called_with(0)
    finally:
        avatar.ignoreAll()
