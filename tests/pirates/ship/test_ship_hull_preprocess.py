import builtins
import unittest
from unittest.mock import Mock, patch

from panda3d.core import GeomNode, ModelNode, NodePath, loadPrcFile, loadPrcFileData

loadPrcFile('config/dev.prc')
loadPrcFileData('', 'audio-library-name null')

if not hasattr(builtins, 'base'):
    from direct.showbase.ShowBase import ShowBase
    ShowBase(windowType='none')

from pirates.ship import ShipGlobals


class ShipHullPreprocessTests(unittest.TestCase):

    def preprocess(self, buildFallbackLods):
        geom = NodePath('hull')
        geom.attachNewNode(GeomNode('static_hull'))
        panel = geom.attachNewNode(ModelNode('panel_High_0'))
        panel.node().setPreserveTransform(ModelNode.PTLocal)
        panel.attachNewNode(GeomNode('panel_geom'))
        fakeLoader = Mock()
        fakeLoader.loadModel.return_value = geom
        with patch.object(ShipGlobals, 'loader', fakeLoader, create=True), \
                patch.object(ShipGlobals, 'hidden', NodePath('hidden'), create=True):
            ShipGlobals.shipGeoms.clear()
            ShipGlobals.preprocessHull('testHull', buildFallbackLods=buildFallbackLods)
        return dict(ShipGlobals.shipGeoms), fakeLoader

    def test_skips_fallback_lods_when_disabled(self):
        shipGeoms, fakeLoader = self.preprocess(False)

        self.assertEqual(set(shipGeoms), {
            'models/shipparts/testHull-geometry_High'})
        self.assertEqual(fakeLoader.loadModel.call_count, 1)

    def test_builds_fallback_lods_when_enabled(self):
        shipGeoms, fakeLoader = self.preprocess(True)

        self.assertEqual(set(shipGeoms), {
            'models/shipparts/testHull-geometry_High',
            'models/shipparts/testHull-geometry_Medium',
            'models/shipparts/testHull-geometry_Low'})
        self.assertEqual(fakeLoader.loadModel.call_count, 1)

