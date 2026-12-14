import sys
import unittest
from unittest import mock

from pirates.piratesgui import MobilePlatform


class MobilePlatformTests(unittest.TestCase):
    def test_explicit_platform_names(self):
        self.assertTrue(MobilePlatform.isAndroid('android'))
        self.assertTrue(MobilePlatform.isAndroid('android-arm64'))
        self.assertTrue(MobilePlatform.isMobile('ios'))
        self.assertTrue(MobilePlatform.isMobile('android'))
        self.assertFalse(MobilePlatform.isMobile('linux'))
        self.assertFalse(MobilePlatform.isMobile('darwin'))

    def test_android_linux_sys_platform_uses_cpython_android_marker(self):
        with mock.patch.object(sys, 'platform', 'linux'), \
                mock.patch.object(sys, 'getandroidapilevel', return_value=36, create=True):
            self.assertTrue(MobilePlatform.isAndroid())
            self.assertTrue(MobilePlatform.isMobile())

    def test_desktop_linux_is_not_treated_as_android(self):
        with mock.patch.object(sys, 'platform', 'linux'), \
                mock.patch.object(sys, 'getandroidapilevel', None, create=True):
            self.assertFalse(MobilePlatform.isAndroid())
            self.assertFalse(MobilePlatform.isMobile())


if __name__ == '__main__':
    unittest.main()
