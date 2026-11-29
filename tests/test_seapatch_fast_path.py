import array
import unittest

from panda3d.core import (ClockObject, Geom, GeomNode, GeomTriangles, GeomVertexData, GeomVertexFormat,
                          GeomVertexWriter, NodePath, PerlinNoise3, Vec2, Vec4)

from libpirates.SeaPatchNode import SeaPatchNode
from libpirates.SeaPatchRoot import SeaPatchRoot


def _grid(name, size, spacing):
    data = GeomVertexData(name, GeomVertexFormat.getV3(), Geom.UHDynamic)
    vertex = GeomVertexWriter(data, 'vertex')
    for i in range(size):
        for j in range(size):
            vertex.addData3f((i - size / 2) * spacing, (j - size / 2) * spacing, 0)
    triangles = GeomTriangles(Geom.UHStatic)
    triangles.addVertices(0, 1, size)
    geom = Geom(data)
    geom.addPrimitive(triangles)
    node = GeomNode(name)
    node.addGeom(geom)
    return node


def _patchRoot(clock):
    patch = SeaPatchRoot()
    patch.m_noise = PerlinNoise3(1, 1, 1, 256, 7)
    patch.setOverallSpeed(0.6)
    patch.setUvSpeed(Vec2(0.0027, 0.00127))
    patch.setThreshold(150.0)
    patch.setRadius(400.0)
    patch.setHighColor(Vec4(1, 1, 1, 1))
    patch.setLowColor(Vec4(0.18, 0.18, 0.18, 0.18))
    waves = ((SeaPatchRoot.WTZ, SeaPatchRoot.WFSin, Vec2(0.83, 0.56), 1, 5.08, 324.7, 1.0),
             (SeaPatchRoot.WTZ, SeaPatchRoot.WFSin, Vec2(0.99, 0.10), 4, 1.2, 96.6, 4.0),
             (SeaPatchRoot.WTZ, SeaPatchRoot.WFNoise, Vec2(0, 0), 2, 0.5, 50.0, 1.0),
             (SeaPatchRoot.WTU, SeaPatchRoot.WFNoise, Vec2(0, 0), 0, 0.1, 60.0, 1.0),
             (SeaPatchRoot.WTV, SeaPatchRoot.WFSin, Vec2(0.5, -0.8), 0, 0.1, 60.0, 1.0))
    for index, (target, func, direction, choppy, amplitude, length, speed) in enumerate(waves):
        patch.enableWave(index)
        patch.setWaveTarget(index, target)
        patch.setWaveFunc(index, func)
        patch.setWaveLength(index, length)
        patch.setWaveDirection(index, direction)
        patch.setChoppyK(index, choppy)
        patch.setWaveAmplitude(index, amplitude)
        patch.setWaveSpeed(index, speed)
    return patch


class SeaPatchFastPathTest(unittest.TestCase):

    def setUp(self):
        self.clock = ClockObject.getGlobalClock()
        self.oldMode = self.clock.getMode()
        self.clock.setMode(ClockObject.MNonRealTime)
        self.clock.setFrameRate(30)
        self.clock.setFrameTime(100.0)

    def tearDown(self):
        self.clock.setMode(self.oldMode)

    def _render(self, fast, wantColor):
        render = NodePath('render')
        center = render.attachNewNode('camera')
        center.setPos(30, -20, 15)
        patch = _patchRoot(self.clock)
        patch.setAnchor(render)
        patch.setCenter(center)
        patch.addFlatWell('well', render, 40, 10, 15, 60)
        node = SeaPatchNode('seapatch', patch)
        node.setWantReflect(0)
        node.setWantColor(wantColor)
        root = render.attachNewNode(node)
        root.attachNewNode(_grid('wave', 24, 25.0))
        flat = root.attachNewNode(_grid('flat', 8, 120.0))
        flat.setTag('flat_sea', 'true')
        flat.setZ(-1)
        node.collectGeometry()
        if not fast:
            node._doFlatFast = lambda *args: False
            node._doWaveFast = lambda *args: False

        for frame in range(3):
            self.clock.tick()
            root.setPos(frame * 7.0, frame * 3.0, 0)
            root.setH(frame * 10.0)
            node.update(root)

        return [array.array('f', bytes(memoryview(data.getArray(0)).cast('B')))
                for data in node.m_flat_geoms + node.m_geoms]

    def testFastPathMatchesGenericPath(self):
        for wantColor in (True, False):
            self.clock.setFrameTime(100.0)
            fast = self._render(True, wantColor)
            self.clock.setFrameTime(100.0)
            slow = self._render(False, wantColor)
            self.assertEqual(len(fast), len(slow))
            for fastData, slowData in zip(fast, slow):
                self.assertEqual(len(fastData), len(slowData))
                for fastValue, slowValue in zip(fastData, slowData):
                    self.assertAlmostEqual(fastValue, slowValue, delta=1e-3 * max(1.0, abs(slowValue)))

            self.assertTrue(any(value != 0.0 for data in fast for value in data))


if __name__ == '__main__':
    unittest.main()
