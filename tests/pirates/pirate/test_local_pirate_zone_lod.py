import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch

from pirates.pirate import LocalPirate as localPirateModule
from pirates.pirate.LocalPirate import LocalPirate


class LocalPirateZoneLODTests(unittest.TestCase):

    def test_enter_zone_lod_runs_shadow_traversal_once_at_end(self):
        traversals = Mock()
        controls = SimpleNamespace(
            getCollisionsActive=Mock(return_value=True),
            cTrav=SimpleNamespace(traverse=traversals.cTrav))
        shadowTrav = SimpleNamespace(traverse=traversals.shadow)
        fakeBase = SimpleNamespace(shadowTrav=shadowTrav)
        fakeEvents = SimpleNamespace(
            doEvents=Mock(), eventQueue=SimpleNamespace(clear=Mock()))
        zoneLOD = SimpleNamespace(
            disableAllLODSpheres=Mock(), enableAllLODSpheres=Mock(),
            clearAllEnabled=Mock())
        pirate = SimpleNamespace(
            controlManager=SimpleNamespace(currentControls=controls),
            collisionsOn=Mock(), collisionsOff=Mock())
        fakeRender = object()

        with patch.object(localPirateModule, 'base', fakeBase, create=True), \
                patch.object(localPirateModule, 'eventMgr', fakeEvents,
                             create=True), \
                patch.object(localPirateModule, 'render', fakeRender,
                             create=True):
            LocalPirate.enterZoneLOD(pirate, zoneLOD)

        self.assertEqual(controls.cTrav.traverse.call_count, 3)
        shadowTrav.traverse.assert_called_once_with(fakeRender)
        self.assertEqual(traversals.mock_calls[-1],
                         ('shadow', (fakeRender,), {}))
        zoneLOD.disableAllLODSpheres.assert_called_once_with()
        zoneLOD.enableAllLODSpheres.assert_called_once_with()
        zoneLOD.clearAllEnabled.assert_called_once_with(True)
        pirate.collisionsOn.assert_called_once_with()
        pirate.collisionsOff.assert_not_called()


if __name__ == '__main__':
    unittest.main()
