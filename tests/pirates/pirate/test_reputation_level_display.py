import builtins
import unittest
from types import SimpleNamespace
from unittest.mock import Mock

from panda3d.core import Filename, loadPrcFile, loadPrcFileData
from tests import REPO_ROOT

RESOURCES = REPO_ROOT.parent / 'resources'
loadPrcFile(Filename.fromOsSpecific(str(REPO_ROOT / 'config' / 'general.prc')))
loadPrcFile(Filename.fromOsSpecific(str(REPO_ROOT / 'config' / 'dev.prc')))
loadPrcFileData('notoriety-test', 'window-type none\naudio-library-name null')
loadPrcFileData('notoriety-test-resources', '\n'.join(
    'model-path %s' % Filename.fromOsSpecific(str(RESOURCES / phase))
    for phase in ('phase_2', 'phase_3', 'phase_4', 'phase_5')))

if not hasattr(builtins, 'base'):
    from direct.showbase.ShowBase import ShowBase
    ShowBase(windowType='none')

from direct.showbase.DirectObject import DirectObject
from direct.showbase.MessengerGlobal import messenger
from pirates.pirate.LocalPirate import LocalPirate
from pirates.piratesgui.GuiManager import GuiManager
from pirates.reputation import ReputationGlobals
from pirates.uberdog.UberDogGlobals import InventoryType


class ReputationLevelDisplayTests(unittest.TestCase):

    def test_global_reputation_total_uses_global_cap(self):
        for level in (25, 27, 28, 39, 40, 41, 100):
            with self.subTest(level=level):
                cappedLevel = min(level, ReputationGlobals.GlobalLevelCap)
                total = ReputationGlobals.getTotalGlobalReputation(
                    InventoryType.OverallRep, level)

                self.assertEqual(total,
                    ReputationGlobals.GlobalReputationAtLevel[cappedLevel])
                self.assertEqual(
                    ReputationGlobals.getLevelFromTotalReputation(
                        InventoryType.OverallRep, total)[0], cappedLevel)

    def test_inventory_initialization_updates_hud_in_order(self):
        events = []
        overallRep = ReputationGlobals.GlobalReputationAtLevel[28] + 6859
        inventory = SimpleNamespace(
            getGoldInPocket=lambda: events.append('gold') or 12,
            getReputation=lambda category: events.append(('rep', category)) or overallRep)
        pirate = SimpleNamespace(
            setMoney=lambda gold: events.append(('money', gold)),
            guiMgr=SimpleNamespace(updateReputation=lambda category, value: events.append(('hud', category, value))),
            refreshInventoryWeapons=lambda: events.append('weapons'))

        LocalPirate.initInventoryGui(pirate, inventory)

        self.assertEqual(events, [
            'gold', ('money', 12), ('rep', InventoryType.OverallRep),
            ('hud', InventoryType.OverallRep, overallRep), 'weapons'])

    def test_registered_accumulator_callback_updates_overall_rep_live(self):
        doId = 551
        calls = []
        listener = DirectObject()
        self.addCleanup(listener.ignoreAll)
        listener.getInventoryId = lambda: doId

        def updateReputation(category, value):
            calls.append((category, value))

        listener.updateReputation = updateReputation

        LocalPirate.acceptReputationUpdates(listener)

        event = 'inventoryAccumulator-%s-%s' % (doId, InventoryType.OverallRep)
        messenger.send(event, [789])
        taskMgr.step()

        self.assertEqual(calls, [(InventoryType.OverallRep, 789)])

    def test_overall_rep_updates_hud_only_and_skill_reputation_stays_independent(self):
        inventory = SimpleNamespace(getStackQuantity=lambda stack: 0)
        meter = Mock()
        skillMeter = Mock()
        cutlassPanelMeter = Mock()
        gui = GuiManager.__new__(GuiManager)
        gui.av = SimpleNamespace(getInventory=lambda: inventory)
        gui.gameGui = SimpleNamespace(repMeter=meter, updateVitae=Mock())
        gui.skillPage = SimpleNamespace(getRep=lambda: InventoryType.CutlassRep, repMeter=skillMeter)
        gui.weaponPage = SimpleNamespace(
            weaponPanels={InventoryType.CutlassRep: SimpleNamespace(repMeter=cutlassPanelMeter)})
        gui.combatTray = SimpleNamespace(updateWeaponRep=Mock())
        gui.barSelection = SimpleNamespace(updateRep=Mock())
        gui._GuiManager__repValues = {}

        GuiManager.updateReputation(gui, InventoryType.CutlassRep, 456)
        meter.update.assert_not_called()
        skillMeter.update.assert_called_once_with(456)
        cutlassPanelMeter.update.assert_called_once_with(456)
        gui.combatTray.updateWeaponRep.assert_called_once_with(InventoryType.CutlassRep, 456)
        gui.barSelection.updateRep.assert_called_once_with(InventoryType.CutlassRep, 456)

        skillMeter.reset_mock()
        cutlassPanelMeter.reset_mock()
        gui.combatTray.updateWeaponRep.reset_mock()
        gui.barSelection.updateRep.reset_mock()
        GuiManager.updateReputation(gui, InventoryType.OverallRep, 789)

        meter.update.assert_called_once_with(789)
        skillMeter.update.assert_not_called()
        cutlassPanelMeter.update.assert_not_called()
        gui.combatTray.updateWeaponRep.assert_not_called()
        gui.barSelection.updateRep.assert_not_called()


if __name__ == '__main__':
    unittest.main()
