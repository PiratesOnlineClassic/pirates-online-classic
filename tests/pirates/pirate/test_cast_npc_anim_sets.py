import builtins
import glob
import importlib.util
import unittest

builtins.__dev__ = False

from panda3d.core import Filename, loadPrcFileData

from tests import REPO_ROOT

loadPrcFileData('', 'window-type none\naudio-library-name null')
if not hasattr(builtins, 'base'):
    from direct.showbase.ShowBase import ShowBase
    ShowBase(windowType='none')

from pirates.leveleditor.CustomAnims import INTERACT_ANIMS
from pirates.pirate import Biped
from pirates.pirate.Human import CastAnimDict

RESOURCES = next((path for path in (REPO_ROOT / 'resources', REPO_ROOT.parent / 'resources')
                  if (path / 'phase_4' / 'models' / 'char' / 'td_idle.bam').is_file()), None)


def loadWorldData(path):
    spec = importlib.util.spec_from_file_location('cast_anim_worlddata', path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return getattr(module, 'objectStruct', None)


def castObjects(objects):
    for key, value in objects.items():
        if isinstance(value, dict):
            customModel = value.get('CustomModel', 'None')
            if customModel and customModel != 'None':
                modelName = customModel.split('_2000')[0].split('_zero')[0]
                if modelName in CastAnimDict:
                    yield key, value, modelName
            yield from castObjects(value)


class CastNPCAnimSetTests(unittest.TestCase):

    def test_tia_dalma_cast_anim_list_binds_a_standing_idle(self):
        # the Port Royal jungle Tia Dalma is authored with the default anim
        # set, whose idle is 'idle'; td_2000's cast list originally bound
        # only her sitting/petting animations, so the Idle state (initial
        # spawn and on return from the compass cutscene) had no animation
        # to play and she stood in a T-pose...
        anims = dict(Biped.tdCustomAnimList)
        self.assertEqual(anims.get('idle'), 'td_idle')
        self.assertEqual(anims.get('sit_idle'), 'td_pet_idle')

    @unittest.skipUnless(RESOURCES, 'game resources are not available')
    def test_tia_dalma_idle_animation_asset_exists(self):
        self.assertTrue(
            (RESOURCES / 'phase_4' / 'models' / 'char' / 'td_idle.bam').is_file())

    def test_every_cast_npc_anim_set_idles_are_bound(self):
        checked = 0
        for path in sorted(glob.glob(str(REPO_ROOT / 'pirates/leveleditor/worldData/*.py'))):
            with open(path, encoding='utf-8', errors='ignore') as worldFile:
                text = worldFile.read()
            if 'CustomModel' not in text or 'models/char/' not in text:
                continue
            objectStruct = loadWorldData(path)
            if not objectStruct:
                continue
            for key, value, modelName in castObjects(objectStruct.get('Objects', {})):
                checked += 1
                animSet = value.get('AnimSet', 'default')
                boundAnims = [anim[0] for anim in CastAnimDict[modelName]]
                for idle in INTERACT_ANIMS.get(animSet, {}).get('idles', []):
                    self.assertIn(idle, boundAnims,
                        '%s (%s) anim set %s asks for %s, which %s does not bind' % (
                            key, path, animSet, idle, modelName))

        self.assertGreater(checked, 0)


if __name__ == '__main__':
    unittest.main()
