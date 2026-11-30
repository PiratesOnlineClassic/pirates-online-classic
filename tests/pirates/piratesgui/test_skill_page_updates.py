import builtins
from types import MethodType, SimpleNamespace
from unittest.mock import MagicMock, Mock, patch

from direct.showbase.DirectObject import DirectObject
from panda3d.core import TextNode
from tests.pirates.pirate.test_player_pirate_ai import makePlayer  # noqa: F401

with patch.object(builtins.loader, 'loadModel', Mock()), \
        patch.object(builtins.loader, 'loadFont', Mock(return_value=TextNode.getDefaultFont())):
    from pirates.pirate.LocalPirate import LocalPirate
from pirates.piratesgui import SkillPage as skill_page_module
from pirates.piratesgui.SkillButton import SkillButton
from pirates.uberdog.UberDogGlobals import InventoryType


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
        tabBar=Mock(), lastUserSelectedTab=None, localMods={}, skillFrames={skill: Mock()},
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
        for dot in rings.values():
            dot.hide.assert_called_once()
        quantities[skill] = 3
        skill_page_module.SkillPage.update(page, InventoryType.CutlassRep)
        for index in range(5):
            rings[index].show.assert_called_once()
        for index in (5, 6):
            rings[index].show.assert_called_once()


def test_confirmed_skill_update_releases_optimistic_rank(monkeypatch):
    skill = InventoryType.CutlassSweep
    inventory = SimpleNamespace(getStackQuantity=Mock(return_value=2))
    monkeypatch.setattr(builtins, 'localAvatar',
                        SimpleNamespace(getInventory=lambda: inventory), raising=False)
    page = SimpleNamespace(localMods={skill: 3}, currentRep=InventoryType.CutlassRep,
                           dataChanged=False, update=Mock())

    skill_page_module.SkillPage.updateSkillUnlock(page, skill)
    assert page.localMods[skill] == 3
    inventory.getStackQuantity.return_value = 3
    skill_page_module.SkillPage.updateSkillUnlock(page, skill)
    assert skill not in page.localMods


def test_grenade_skill_inventory_events_refresh_the_gui():
    avatar = DirectObject()
    avatar.getInventoryId = lambda: 42
    avatar.guiMgr = SimpleNamespace(updateSkillUnlock=Mock(return_value=None))
    try:
        LocalPirate.listenSkillUpdates(avatar)
        for skill in (InventoryType.begin_WeaponSkillGrenade,
                      InventoryType.end_WeaponSkillGrenade - 1):
            builtins.messenger.send('inventoryQuantity-42-%s' % skill, [2])
            avatar.guiMgr.updateSkillUnlock.assert_called_with(skill, 2)
        assert avatar.guiMgr.updateSkillUnlock.call_count == 2
    finally:
        avatar.ignoreAll()
