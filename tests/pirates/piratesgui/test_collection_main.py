import builtins
import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch

from panda3d.core import Filename, loadPrcFile, loadPrcFileData

from tests import REPO_ROOT


RESOURCES = next((path for path in (REPO_ROOT / 'resources', REPO_ROOT.parent / 'resources')
                  if (path / 'phase_2' / 'models' / 'gui' / 'gui_treasure_window_b.bam').is_file()), None)

loadPrcFile(Filename.fromOsSpecific(str(REPO_ROOT / 'config' / 'general.prc')))
loadPrcFile(Filename.fromOsSpecific(str(REPO_ROOT / 'config' / 'dev.prc')))
loadPrcFileData('collection-main-test', 'window-type none\naudio-library-name null')
if RESOURCES:
    loadPrcFileData('collection-main-resources', '\n'.join(
        'model-path %s' % Filename.fromOsSpecific(str(RESOURCES / phase))
        for phase in ('phase_2', 'phase_3', 'phase_4', 'phase_5')))

if not hasattr(builtins, 'base'):
    from direct.showbase.ShowBase import ShowBase
    ShowBase(windowType='none')

from pirates.piratesgui import PiratesGuiGlobals
from pirates.piratesgui.CollectionMain import CollectionMain
from pirates.uberdog.UberDogGlobals import InventoryType


@unittest.skipUnless(RESOURCES, 'game GUI resources are not available')
class CollectionMainTests(unittest.TestCase):

    def setUp(self):
        self.setKeys = list(InventoryType.Collection_Sets[:5])
        stacks = {setKey: 1 for setKey in self.setKeys}
        inventory = SimpleNamespace(getStackQuantity=lambda key: stacks.get(key, 0))
        self.guiMgr = SimpleNamespace(showSubCollection=Mock())
        self.avatar = SimpleNamespace(
            getInventory=lambda: inventory, getMoney=lambda: 0, guiMgr=self.guiMgr)
        self.avatar_patch = patch.object(builtins, 'localAvatar', self.avatar, create=True)
        self.avatar_patch.start()
        self.addCleanup(self.avatar_patch.stop)
        hadLocalAvatar = hasattr(builtins.base, 'localAvatar')
        previousLocalAvatar = getattr(builtins.base, 'localAvatar', None)
        builtins.base.localAvatar = self.avatar

        def restoreLocalAvatar():
            if hadLocalAvatar:
                builtins.base.localAvatar = previousLocalAvatar
            elif hasattr(builtins.base, 'localAvatar'):
                del builtins.base.localAvatar

        self.addCleanup(restoreLocalAvatar)
        cr_patch = patch.object(
            builtins.base, 'cr',
            SimpleNamespace(config=SimpleNamespace(GetBool=lambda *args: False)),
            create=True)
        cr_patch.start()
        self.addCleanup(cr_patch.stop)

    def test_collection_icons_align_with_their_slot_rows(self):
        page = CollectionMain()
        self.addCleanup(page.destroy)
        page.refreshList()

        localHeight = PiratesGuiGlobals.InventoryPanelHeight - 0.2
        for index, setKey in enumerate(self.setKeys):
            self.assertIn(setKey, page.setPics)
            pic = page.setPics[setKey]
            self.assertAlmostEqual(pic.getX(), 0.24 + 0.18 * (index % 4))
            self.assertAlmostEqual(
                pic.getZ(), localHeight - 0.4 - 0.18 * (1 + index // 4))

    def test_collection_buttons_open_their_own_pages(self):
        page = CollectionMain()
        self.addCleanup(page.destroy)
        page.refreshList()

        for setKey in self.setKeys:
            page.setPics[setKey].commandFunc(None)

        self.assertEqual(
            [call.kwargs['setKey'] for call in self.guiMgr.showSubCollection.call_args_list],
            self.setKeys)


if __name__ == '__main__':
    unittest.main()
