import ast
import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch

from panda3d.core import NodePath, PointLight, Vec3

from pirates.effects import DynamicLight
from pirates.world import WorldCreatorBase
from tests import REPO_ROOT


def loadMethods(path, className, names, namespace):
    tree = ast.parse((REPO_ROOT / path).read_text())
    if className is not None:
        tree = next(node for node in tree.body
                    if isinstance(node, ast.ClassDef) and node.name == className)
    selected = [node for node in tree.body
                if isinstance(node, ast.FunctionDef) and node.name in names]
    exec(compile(ast.Module(body=selected, type_ignores=[]), path, 'exec'), namespace)
    return {node.name: namespace[node.name] for node in selected}


class LightArea(NodePath):
    def __init__(self):
        NodePath.__init__(self, 'area')
        self.dynamicLights = []
        self.addChildObj = Mock(side_effect=lambda *args, **kwargs: self.attachNewNode('prop'))

    def addLight(self, light):
        self.dynamicLights.append(light)


class DynamicLightLoadingTests(unittest.TestCase):
    def setUp(self):
        self.render = NodePath('render')
        self.area = LightArea()
        self.area.reparentTo(self.render)
        self.uidMgr = SimpleNamespace(getDoId=lambda uid: 10, uid2obj={}, addUidCallback=Mock())
        self.activeWorld = SimpleNamespace(
            addPlayerSpawnPt=Mock(), addPlayerBootPt=Mock(), addCutsceneOriginNode=Mock())
        self.base = SimpleNamespace(
            config=SimpleNamespace(GetBool=lambda name, default: False),
            cr=SimpleNamespace(uidMgr=self.uidMgr, doId2do={10: self.area},
                               activeWorld=self.activeWorld))
        self.loader = Mock()
        self.patches = [
            patch.object(DynamicLight, 'render', self.render, create=True),
            patch.object(DynamicLight, 'base', self.base, create=True),
            patch.object(DynamicLight, 'loader', self.loader, create=True),
        ]
        for item in self.patches:
            item.start()
            self.addCleanup(item.stop)
        namespace = dict(render=self.render, base=self.base, DynamicLight=DynamicLight,
                         Vec3=Vec3)
        factory = loadMethods('pirates/leveleditor/EditorGlobals.py', None,
                              {'LightDynamic'}, namespace)['LightDynamic']
        namespace.update(
            WorldCreatorBase=WorldCreatorBase, NodePath=NodePath,
            EditorGlobals=SimpleNamespace(LightDynamic=factory),
            ClientArea=SimpleNamespace(ClientArea=type('ClientArea', (), {})),
            OTPRender=SimpleNamespace(renderReflection=Mock()))
        creatorMethods = loadMethods(
            'pirates/world/WorldCreator.py', 'WorldCreator',
            {'createObject', 'createDynamicLight', 'loadObject'}, namespace)
        creatorMethods.update(loadMethods(
            'pirates/world/WorldCreatorBase.py', 'WorldCreatorBase',
            {'loadObjectDict'}, namespace))
        self.creator = type('Creator', (), creatorMethods)()
        categories = {'Light - Dynamic': 'PROP_OBJ', 'Barrel': 'PROP_OBJ'}
        self.creator.findObjectCategory = lambda objType: categories.get(objType)
        self.creator.notify = Mock()
        self.creator.cr = self.base.cr
        self.creator.propNum = 0

    def tearDown(self):
        for light in self.area.dynamicLights:
            light.turnOff()
            light.removeNode()
        self.render.removeNode()

    def lightData(self, **overrides):
        data = {
            'Type': 'Light - Dynamic',
            'LightType': 'POINT',
            'Pos': Vec3(1, 2, 3),
            'Hpr': Vec3(0, 0, 0),
            'Intensity': '0.5',
            'Attenuation': '0.005',
            'Visual': {'Color': (1, 0.8, 0.5, 1),
                       'Model': 'models/props/light_tool_bulb'},
        }
        data.update(overrides)
        return data

    def create(self, data, dynamic=1, actualParent=None):
        return self.creator.createObject(
            data, self.area, 'area', 'light', dynamic,
            actualParentObj=actualParent)[0]

    def test_static_pass_does_not_load_editor_bulb_as_geometry(self):
        self.assertIsNone(self.create(self.lightData(), dynamic=0))
        self.area.addChildObj.assert_not_called()
        self.assertEqual(self.area.dynamicLights, [])

    def test_runtime_creates_enabled_light_without_bulb_and_preserves_prop_loading(self):
        self.assertIsNone(self.create(self.lightData()))
        light = self.uidMgr.uid2obj['light']
        self.assertIsInstance(light, DynamicLight.DynamicLight)
        self.assertIsInstance(light.light, PointLight)
        self.assertEqual(light.getParent(), self.area)
        self.assertTrue(self.render.hasLight(light.lightNodePath))
        self.assertEqual(self.area.dynamicLights, [light])
        self.area.addChildObj.assert_not_called()
        self.loader.loadModelCopy.assert_not_called()
        # prop geometry loads in the dynamic pass only; the static pass
        # must not load it again...
        self.assertIsNone(
            self.create({'Type': 'Barrel', 'Visual': {'Model': 'barrel'}}, dynamic=0))
        self.area.addChildObj.assert_not_called()
        prop = self.create({'Type': 'Barrel', 'Visual': {'Model': 'barrel'}}, dynamic=1)
        self.assertFalse(prop.isEmpty())
        self.area.addChildObj.assert_called_once()

    def test_static_pass_registers_spawn_nested_under_a_prop(self):
        # spawn nodes parented to props (piers, forts) are registered by
        # the static pass; skipping the prop's geometry must still walk
        # its nested objects exactly once...
        barrel = {
            'Type': 'Barrel', 'Visual': {'Model': 'barrel'},
            'Objects': {
                'spawn1': {
                    'Type': 'Player Spawn Node',
                    'Pos': (1, 2, 3), 'Hpr': (0, 90, 0), 'Index': 2,
                },
            },
        }
        self.creator.loadObject(barrel, self.area, 'area', 'barrel', 0)
        self.area.addChildObj.assert_not_called()
        self.activeWorld.addPlayerSpawnPt.assert_called_once_with(
            self.area, (1, 2, 3, 0, 90, 0), 2)

    def test_static_pass_cutscene_under_prop_keeps_prop_transform(self):
        # cutscene origins attach to their actual parent, so walking
        # nested objects of a skipped prop must still apply the prop's
        # authored transform, as the old geometry-loading pass did...
        barrel = {
            'Type': 'Barrel', 'Visual': {'Model': 'barrel'},
            'Pos': (10, 0, 0), 'Hpr': (90, 0, 0),
            'Objects': {
                'cut1': {
                    'Type': 'Cutscene Origin Node',
                    'Pos': (2, 0, 0), 'Hpr': (0, 30, 0),
                    'CutsceneId': 'test_cutscene',
                },
            },
        }
        self.creator.loadObject(barrel, self.area, 'area', 'barrel', 0)
        self.area.addChildObj.assert_not_called()

        self.activeWorld.addCutsceneOriginNode.assert_called_once()
        node, name = self.activeWorld.addCutsceneOriginNode.call_args.args
        self.assertEqual(name, 'test_cutscene')
        # prop transform (10,0,0 / heading 90) composed with the
        # cutscene's local (2,0,0 / pitch 30), as a child of the prop
        # it would have been before the static pass skipped the prop...
        pos = node.getPos(self.area)
        self.assertAlmostEqual(pos.getX(), 10.0, places=4)
        self.assertAlmostEqual(pos.getY(), 2.0, places=4)
        self.assertAlmostEqual(pos.getZ(), 0.0, places=4)
        hpr = node.getHpr(self.area)
        self.assertAlmostEqual(hpr[0], 90.0, places=3)
        self.assertAlmostEqual(hpr[1], 30.0, places=3)


if __name__ == '__main__':
    unittest.main()
