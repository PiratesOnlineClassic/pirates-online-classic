import builtins
from types import SimpleNamespace
from unittest.mock import MagicMock, Mock, patch

import pytest
from panda3d.core import TextNode
from direct.task import Task

from tests.pirates.pirate.test_player_pirate_ai import makePlayer  # noqa: F401
from pirates.battle import WeaponGlobals
from pirates.uberdog.UberDogGlobals import InventoryType

with patch.object(builtins.loader, 'loadModel', Mock()), \
        patch.object(builtins.loader, 'loadFont', Mock(return_value=TextNode.getDefaultFont())):
    from pirates.pirate import LocalPirate  # noqa: F401
    from pirates.piratesgui import CombatTray as combat_module
    from pirates.piratesgui.CombatTray import CombatTray


@pytest.fixture
def tray(monkeypatch):
    task_manager = SimpleNamespace(add=Mock(), remove=Mock())
    inventory = SimpleNamespace(getStackQuantity=Mock(return_value=2))
    avatar = SimpleNamespace(currentWeaponId=1, currentTarget=None, getInventory=lambda: inventory)
    monkeypatch.setattr(builtins, 'taskMgr', task_manager, raising=False)
    monkeypatch.setattr(builtins, 'localAvatar', avatar, raising=False)
    monkeypatch.setattr(builtins.base, 'localAvatar', SimpleNamespace(getDoId=lambda: 1), raising=False)
    monkeypatch.setattr(WeaponGlobals, 'getAttackMaxCharge', lambda *args: 2)
    monkeypatch.setattr(combat_module.Freebooter, 'getPaidStatus', lambda avatarId: True)

    tray = CombatTray.__new__(CombatTray)
    tray.CHARGE_MODE_TIME_THRESHOLD = 0.3
    tray.ammoSkillId = 1
    tray.lastAmmoSkillId = {}
    tray.currentWeaponState = None
    tray.weaponMode = WeaponGlobals.FIREARM
    tray.chargeMeter = SimpleNamespace(hide=Mock(), show=Mock())
    tray.chargeMeterBar = {}
    tray.skillMapping = {'action': [101, 102]}
    tray.skillTray = SimpleNamespace(updateSkillTray=Mock())
    tray.trySkill = Mock()
    return tray


@pytest.mark.parametrize('weapon_mode', [WeaponGlobals.FIREARM, WeaponGlobals.GRENADE])
def test_quick_release_uses_basic_attack_without_negative_charge(tray, weapon_mode):
    tray.weaponMode = weapon_mode
    tray.beginButtonCharge()
    tray.processInput('action-up')

    tray.trySkill.assert_called_once_with(101, 1, charge=0)


def test_release_after_charge_preserves_charge(tray):
    tray.beginButtonCharge()
    tray.chargeTime = 1.2
    tray.processInput('action-up')

    tray.trySkill.assert_called_once_with(102, 1, charge=1.2)


def test_cancelled_charge_cannot_carry_over_to_new_ammo(tray):
    tray.beginButtonCharge()
    tray.chargeTime = 1.2
    tray.setAmmoSkillId(2)
    tray.processInput('action-up')

    tray.trySkill.assert_called_once_with(101, 2, charge=0)


def test_charging_task_stops_when_weapon_changes(tray):
    tray.beginButtonCharge()
    tray.chargeTime = 1.2
    tray.weaponMode = WeaponGlobals.STAFF

    assert tray.buttonCharging(SimpleNamespace(time=1.2)) == Task.done
    assert tray.chargeTime < 0
    assert not tray.chargeMeter.show.called


def test_weapon_update_cancels_charge_before_next_task_tick(tray, monkeypatch):
    monkeypatch.setattr(combat_module, 'WeaponButton', MagicMock())
    monkeypatch.setattr(builtins, 'messenger', SimpleNamespace(send=Mock()), raising=False)
    tray.weaponButtons = {}
    tray.resetComboLevel = Mock()
    tray.skillsHidden = True
    tray.setCurrentWeapon(InventoryType.PistolWeaponL1, True)
    tray.beginButtonCharge()
    tray.chargeTime = 1.2
    tray.setCurrentWeapon(InventoryType.PistolWeaponL2, True)

    assert tray.chargeTime < 0
    tray.chargeMeter.hide.assert_called()


def test_refreshing_unchanged_weapon_does_not_cancel_charge(tray, monkeypatch):
    monkeypatch.setattr(combat_module, 'WeaponButton', MagicMock())
    monkeypatch.setattr(builtins, 'messenger', SimpleNamespace(send=Mock()), raising=False)
    tray.weaponButtons = {}
    tray.resetComboLevel = Mock()
    tray.skillsHidden = True
    tray.setCurrentWeapon(InventoryType.PistolWeaponL1, True)
    tray.beginButtonCharge()
    tray.chargeTime = 1.2
    tray.setCurrentWeapon(InventoryType.PistolWeaponL1, True)

    assert tray.chargeTime == 1.2


def test_interrupted_charge_releases_as_basic_attack(tray):
    tray.beginButtonCharge()
    tray.chargeTime = 1.2
    tray.taskTime = 1.5
    tray.interruptCharge()
    tray.processInput('action-up')

    tray.trySkill.assert_called_once_with(101, 1, charge=0)
