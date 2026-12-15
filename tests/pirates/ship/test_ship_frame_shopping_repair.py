import builtins
import unittest
from types import SimpleNamespace
from unittest.mock import MagicMock, Mock, patch

from panda3d.core import loadPrcFile, loadPrcFileData

loadPrcFile('config/general.prc')
loadPrcFile('config/dev.prc')
loadPrcFileData('', 'audio-library-name null')

if not hasattr(builtins, 'base'):
    from direct.showbase.ShowBase import ShowBase
    ShowBase(windowType='none')

# test_ship_ai's bootstrap installs an empty WeaponGlobals stub at import
# time; ShipFrameShopping -> PVPGlobals needs the real skill data, so evict
# the stub (if an earlier-collected suite installed it) and load the real
# tables. Suites that imported the stub keep their own references.
import sys
_existing = sys.modules.get('pirates.battle.WeaponGlobals')
if _existing is not None and not getattr(_existing, '__skillInfo', None):
    del sys.modules['pirates.battle.WeaponGlobals']
    sys.modules.pop('pirates.pvp.PVPGlobals', None)
    _battlePkg = sys.modules.get('pirates.battle')
    if _battlePkg is not None and 'WeaponGlobals' in _battlePkg.__dict__:
        del _battlePkg.__dict__['WeaponGlobals']

from pirates.battle import WeaponGlobals  # noqa: F401,E402

from direct.gui.DirectGui import DGG

try:
    from pirates.piratesgui import ShipFrameShopping as shoppingModule
    from pirates.piratesgui.ShipFrameShopping import ShipFrameShopping
except Exception:
    shoppingModule = None
    ShipFrameShopping = None


def makeFrame(mode):
    frame = MagicMock(spec=ShipFrameShopping)
    frame.button = {}
    frame.__getitem__ = Mock(side_effect=lambda key: mode if key == 'mode' else None)
    return frame


def makeOV(state, hp, maxHp):
    return SimpleNamespace(state=state, Hp=hp, maxHp=maxHp)


class ShipFrameShoppingRepairTests(unittest.TestCase):

    def setUp(self):
        if ShipFrameShopping is None:
            self.skipTest('ShipFrameShopping unavailable when WeaponGlobals is stubbed')

    def enable(self, frame, shipOV):
        with patch.object(shoppingModule, 'ShipSnapshot', Mock()):
            ShipFrameShopping.enableStatsOV(frame, shipOV)
        return frame.button['state']

    def test_sunk_ship_can_be_repaired(self):
        frame = makeFrame('repair')
        self.assertEqual(self.enable(frame, makeOV('Sunk', 0, 100)), DGG.NORMAL)

    def test_undamaged_ship_cannot_be_repaired(self):
        frame = makeFrame('repair')
        self.assertEqual(self.enable(frame, makeOV('Off', 100, 100)), DGG.DISABLED)

    def test_damaged_bottled_ship_can_be_repaired(self):
        frame = makeFrame('repair')
        self.assertEqual(self.enable(frame, makeOV('Off', 40, 100)), DGG.NORMAL)

    def test_put_away_damaged_ship_can_be_repaired(self):
        # a ship sunk this session can end up PutAway (crew departed for
        # jail); in port either way, and the server accepts both states
        frame = makeFrame('repair')
        self.assertEqual(self.enable(frame, makeOV('PutAway', 0, 100)), DGG.NORMAL)

    def test_docked_ship_can_be_repaired(self):
        # the server accepts repairs for Docked ships too
        # (DistributedShopKeeperAI.requestPurchaseRepair)...
        frame = makeFrame('repair')
        self.assertEqual(self.enable(frame, makeOV('Docked', 40, 100)), DGG.NORMAL)

    def test_sunk_ship_stays_disabled_outside_repair_mode(self):
        frame = makeFrame('sell')
        self.assertEqual(self.enable(frame, makeOV('Sunk', 0, 100)), DGG.DISABLED)


if __name__ == '__main__':
    unittest.main()
