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
loadPrcFileData('chest-page-test', 'window-type none\naudio-library-name null')
if RESOURCES:
    loadPrcFileData('chest-page-resources', '\n'.join(
        'model-path %s' % Filename.fromOsSpecific(str(RESOURCES / phase))
        for phase in ('phase_2', 'phase_3', 'phase_4', 'phase_5')))

if not hasattr(builtins, 'base'):
    from direct.showbase.ShowBase import ShowBase
    ShowBase(windowType='none')

from direct.gui import DirectGuiGlobals as DGG
from direct.showbase.DirectObject import DirectObject
from pirates.pirate import TitleGlobals
from pirates.piratesgui.ChestPanel import ChestPanel
from pirates.piratesgui.ChestTray import ChestTray
from pirates.piratesgui.ClothingPage import ClothingPage
from pirates.piratesgui.InventoryPage import InventoryPage
from pirates.piratesgui.TitlesPage import TitlesPage
from pirates.uberdog.UberDogGlobals import InventoryType


@unittest.skipUnless(RESOURCES, 'game GUI resources are not available')
class ChestPagesTests(unittest.TestCase):
    def setUp(self):
        self.stacks = {
            InventoryType.PVPTotalInfamyLand: TitleGlobals.RenownBreakpointsLand[2],
            InventoryType.PVPTotalInfamySea: TitleGlobals.RenownBreakpointsSea[1],
        }
        inventory = SimpleNamespace(getStackQuantity=lambda key: self.stacks.get(key, 0))
        self.avatar = SimpleNamespace(
            getInventory=lambda: inventory, getFounder=lambda: False,
            badge=None, shipBadge=None,
            sendRequestSetBadgeIcon=Mock(), sendRequestSetShipBadgeIcon=Mock())
        self.avatar_patch = patch.object(builtins, 'localAvatar', self.avatar, create=True)
        self.avatar_patch.start()
        self.addCleanup(self.avatar_patch.stop)

    def make_titles_page(self):
        page = TitlesPage()
        self.addCleanup(page.destroy)
        page.refresh()
        return page

    def panel(self, page, title_id):
        return next(panel for panel in page.titles if panel.titleId == title_id)

    @patch.object(ChestTray, 'WantClothingPage', True)
    @patch.object(ChestTray, 'WantTitlesPage', True)
    def test_clothing_and_titles_buttons_are_enabled_and_lookout_icon_aligns(self):
        tray = ChestTray(parent=aspect2d, parentMgr=None)
        self.addCleanup(tray.destroy)
        self.assertIn(tray.clothingButton, tray.buttons)
        self.assertIn(tray.titlesButton, tray.buttons)
        self.assertAlmostEqual(tray.lookoutButtonImage.getZ(), tray.lookoutButton.getZ() + 0.055)
        listener = DirectObject()
        self.addCleanup(listener.ignoreAll)
        clothing, titles = Mock(return_value=None), Mock(return_value=None)
        listener.accept('guiMgrToggleClothing', clothing)
        listener.accept('guiMgrToggleTitles', titles)
        tray.clothingButton.commandFunc(None)
        tray.titlesButton.commandFunc(None)
        clothing.assert_called_once_with(None)
        titles.assert_called_once_with(None)

    def test_feature_overrides_keep_the_lookout_icon_aligned(self):
        for clothing in (False, True):
            for titles in (False, True):
                with self.subTest(clothing=clothing, titles=titles), \
                        patch.object(ChestTray, 'WantClothingPage', clothing), \
                        patch.object(ChestTray, 'WantTitlesPage', titles):
                    tray = ChestTray(parent=aspect2d, parentMgr=None)
                    try:
                        self.assertEqual(hasattr(tray, 'clothingButton'), clothing)
                        self.assertEqual(hasattr(tray, 'titlesButton'), titles)
                        self.assertAlmostEqual(tray.lookoutButtonImage.getZ(), tray.lookoutButton.getZ() + 0.055)
                    finally:
                        tray.destroy()

    def test_clothing_page_explains_where_to_manage_clothes(self):
        page = ClothingPage()
        self.addCleanup(page.destroy)
        self.assertIn('tailor', page.infoLabel['text'].lower())

    def test_both_pages_open_in_the_sea_chest(self):
        chest = ChestPanel(parent=aspect2d)
        self.addCleanup(chest.destroy)
        chest.show()
        chest.addPage(InventoryPage())
        clothing = ClothingPage()
        titles = TitlesPage()
        chest.addPage(clothing)
        chest.addPage(titles)
        for page in (clothing, titles):
            chest.setPage(page)
            self.assertIs(chest.getCurPage(), page)
            self.assertFalse(page.isHidden())

    def test_titles_page_renders_earned_and_unearned_ranks(self):
        page = self.make_titles_page()
        land = self.panel(page, TitleGlobals.LandPVPTitle)
        founder = self.panel(page, TitleGlobals.FounderTitle)
        self.assertEqual(land.rank, 2)
        self.assertAlmostEqual(land.iconFrame['image_scale'][0], 0.15)
        self.assertEqual(founder.rank, 0)
        self.assertEqual(founder.landButton['state'], DGG.DISABLED)
        self.assertEqual(founder.seaButton['state'], DGG.DISABLED)
        land_header_right = page.displayTitleLandFrame.getX() + page.displayTitleLandFrame.getBounds()[1]
        sea_header_left = page.displayTitleSeaFrame.getX() + page.displayTitleSeaFrame.getBounds()[0]
        self.assertLess(land_header_right, sea_header_left)

    def test_land_and_sea_selections_send_independent_badge_requests(self):
        page = self.make_titles_page()
        land = self.panel(page, TitleGlobals.LandPVPTitle)
        sea = self.panel(page, TitleGlobals.ShipPVPTitle)

        land.landButton.commandFunc(None)
        sea.seaButton.commandFunc(None)
        self.avatar.sendRequestSetBadgeIcon.assert_called_once_with(land.titleId, 2)
        self.avatar.sendRequestSetShipBadgeIcon.assert_called_once_with(sea.titleId, 1)

        sea.landButton.commandFunc(None)
        self.assertFalse(land.landActive)
        self.assertTrue(sea.landActive)
        self.avatar.sendRequestSetBadgeIcon.assert_called_with(sea.titleId, 1)
        self.assertEqual(self.avatar.sendRequestSetBadgeIcon.call_count, 2)

        sea.seaButton.commandFunc(None)
        self.avatar.sendRequestSetShipBadgeIcon.assert_called_with(-1, -1)

    def test_server_badges_sync_without_sending_requests_back(self):
        self.avatar.badge = (TitleGlobals.LandPVPTitle, 2)
        self.avatar.shipBadge = (TitleGlobals.ShipPVPTitle, 1)
        page = self.make_titles_page()
        self.assertTrue(self.panel(page, TitleGlobals.LandPVPTitle).landActive)
        self.assertTrue(self.panel(page, TitleGlobals.ShipPVPTitle).seaActive)
        page.initLandTitleActive(-1)
        page.initSeaTitleActive(-1)
        self.assertEqual(page.selectedLandIndex, -1)
        self.assertEqual(page.selectedSeaIndex, -1)
        self.avatar.sendRequestSetBadgeIcon.assert_not_called()
        self.avatar.sendRequestSetShipBadgeIcon.assert_not_called()

    def test_founder_title_uses_founder_status_not_inventory(self):
        self.avatar.getFounder = lambda: True
        self.avatar.getInventory = lambda: None
        page = self.make_titles_page()
        founder = self.panel(page, TitleGlobals.FounderTitle)
        self.assertEqual(founder.rank, 1)
        founder.landToggle()
        self.avatar.sendRequestSetBadgeIcon.assert_called_once_with(TitleGlobals.FounderTitle, 1)

    def test_existing_unearned_badge_can_still_be_removed(self):
        self.avatar.badge = (TitleGlobals.FounderTitle, 1)
        page = self.make_titles_page()
        founder = self.panel(page, TitleGlobals.FounderTitle)
        self.assertEqual(founder.rank, 0)
        self.assertEqual(founder.landButton['state'], DGG.NORMAL)
        founder.landToggle()
        self.avatar.sendRequestSetBadgeIcon.assert_called_once_with(-1, -1)


if __name__ == '__main__':
    unittest.main()
