"""Small platform capability helpers shared by mobile UI and storage code."""

import sys


def isAndroid(platform=None):
    if platform is not None:
        return platform == 'android' or platform.startswith('android-')
    if sys.platform == 'android':
        return True
    # CPython built for Android currently reports "linux" on some toolchains.
    return (sys.platform.startswith('linux')
            and callable(getattr(sys, 'getandroidapilevel', None)))


def isMobile(platform=None):
    if platform is None:
        platform = sys.platform
        return platform == 'ios' or isAndroid()
    return platform == 'ios' or isAndroid(platform)
