import builtins
import unittest
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

from panda3d.core import Filename, VirtualFileSystem, loadPrcFile, loadPrcFileData

loadPrcFile('config/dev.prc')
loadPrcFileData('', 'audio-library-name null')

HAVE_RESOURCES = VirtualFileSystem.getGlobalPtr().exists(Filename('../resources/phase_2/etc/WeaponGlobals.pkl'))

if not hasattr(builtins, 'base'):
    from direct.showbase.ShowBase import ShowBase
    ShowBase(windowType='none')

from pirates.piratesgui import SkillButton
from pirates.uberdog.UberDogGlobals import InventoryType


class FormatSkillDescriptionTests(unittest.TestCase):

    def test_extra_stats_are_dropped(self):
        self.assertEqual(SkillButton.formatSkillDescription('up %d%%!', (25, 7)), 'up 25%!')

    def test_missing_stats_are_zero(self):
        self.assertEqual(SkillButton.formatSkillDescription('%d to %d', (3,)), '3 to 0')


@unittest.skipUnless(HAVE_RESOURCES, 'the game resources are required')
class CreateHelpFrameTests(unittest.TestCase):

    def createHelpText(self, skillId, rank):
        button = SkillButton.SkillButton.__new__(SkillButton.SkillButton)
        button.helpFrame = None
        button.skillId = skillId
        button.skillRank = rank
        button.showUpgrade = 1
        button.showIcon = 1
        texts = []
        inventory = SimpleNamespace(getStackQuantity=lambda itemId: 1)
        avatar = SimpleNamespace(getInventory=lambda: inventory, getLevel=lambda: 10)

        def frame(*args, **kw):
            texts.append(kw.get('text'))
            return MagicMock(getHeight=lambda: 0.1, getPos=lambda *a: (0, 0, 0))

        with patch.object(SkillButton, 'DirectFrame', side_effect=frame), \
             patch.object(SkillButton, 'BorderFrame', side_effect=frame), \
             patch.object(builtins, 'localAvatar', avatar, create=True):
            button.createHelpFrame()
        return max(filter(None, texts), key=len)

    def test_cannon_shoot_describes_its_recharge_bonus(self):
        # its recharge stat used to be formatted without the text that consumes it
        self.assertIn('Cannon firing rate increased by', self.createHelpText(InventoryType.CannonShoot, 2))

    def test_effect_without_upgrade_text_or_duration(self):
        self.createHelpText(InventoryType.ShipRepairKit, 1)
        self.createHelpText(InventoryType.MeleeJab, 1)
