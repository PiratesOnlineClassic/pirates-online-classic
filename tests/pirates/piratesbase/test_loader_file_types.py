from types import SimpleNamespace
from unittest.mock import patch

from direct.showbase.Loader import Loader

from pirates.piratesbase.LoaderFileTypes import cachePythonFileTypesScan


def test_loader_model_loads_scan_entry_points_once():
    cachePythonFileTypesScan(Loader)
    original_loaded = Loader._loadedPythonFileTypes

    class TestLoader(Loader):
        def loadModel(self, path, **kwargs):
            type(self)._loadPythonFileTypes()
            return None

    try:
        Loader._loadedPythonFileTypes = False
        entries = SimpleNamespace(select=lambda group: ())
        with patch('importlib.metadata.entry_points', return_value=entries) as entry_points:
            loader = TestLoader.__new__(TestLoader)
            assert loader.loadModel('missing-model') is None
            assert loader.loadModel('models/extensionless') is None
            assert loader.loadModel('another-missing-model.bam') is None

        entry_points.assert_called_once_with()
    finally:
        Loader._loadedPythonFileTypes = original_loaded
