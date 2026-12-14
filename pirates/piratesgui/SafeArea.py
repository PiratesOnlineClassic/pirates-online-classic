"""Keeps edge-anchored aspect2d GUI clear of iOS display cutouts.

On iOS the eight ShowBase edge anchors (base.a2dTopLeft ... a2dBottomCenter)
are moved inward by the device safe-area insets, so every HUD element parented
to them avoids the notch and the home indicator. Their unscaled ``Ns`` twins
keep the raw screen edges for full-bleed overlays. Desktop is unchanged.
"""

from direct.showbase.DirectObject import DirectObject
from pirates.piratesgui import MobilePlatform

# Landscape iPhone 12 Pro Max (926x428 pt) safe-area insets as
# (top, left, bottom, right) points, used when UIKit cannot report them.
# iOS reports the notch inset on both long-axis sides.
FALLBACK_INSETS_POINTS = (0.0, 47.0, 21.0, 47.0)
FALLBACK_REFERENCE_HEIGHT = 428.0
# Home-button iPhones and iPads are at most ~1.78:1; notched phones are ~2.16:1.
NOTCHED_MIN_ASPECT = 2.0
# Modal dialogs are scaled up on iOS so their ~0.08-unit buttons become touch-sized.
# (A global UI scale is not safe: the chest panel and tall chat overflow at 1.25.)
TOUCH_DIALOG_SCALE = 1.35

# (anchor attribute, horizontal side, vertical side); -1 left/bottom, 1 right/top.
ANCHORS = (
    ('a2dTopLeft', -1, 1), ('a2dTopCenter', 0, 1), ('a2dTopRight', 1, 1),
    ('a2dLeftCenter', -1, 0), ('a2dRightCenter', 1, 0),
    ('a2dBottomLeft', -1, -1), ('a2dBottomCenter', 0, -1), ('a2dBottomRight', 1, -1),
)


def isEnabled(config, platform=None):
    return MobilePlatform.isMobile(platform) and config.GetBool('want-safe-area', True)


def dialogScale(platform=None):
    return TOUCH_DIALOG_SCALE if MobilePlatform.isMobile(platform) else 1.0


def fallbackFractions(aspectRatio):
    if aspectRatio < NOTCHED_MIN_ASPECT:
        return (0.0, 0.0, 0.0, 0.0)
    top, left, bottom, right = FALLBACK_INSETS_POINTS
    height = FALLBACK_REFERENCE_HEIGHT
    width = height * aspectRatio
    return (top / height, left / width, bottom / height, right / width)


def hostFractions():
    try:
        import ios_game_uikit
        return ios_game_uikit.safe_area_fractions()
    except Exception:
        return None


def androidFractions(base=None):
    """Read the WindowInsets fractions published by the Android host bridge."""
    if base is None:
        import builtins
        base = builtins.base
    provider = getattr(base, 'androidSafeAreaFractions', None)
    if callable(provider):
        return provider()
    return None


def getBounds(base=None):
    """(left, right, bottom, top) of the usable aspect2d area."""
    if base is None:
        import builtins
        base = builtins.base
    safeArea = getattr(base, 'safeArea', None)
    if safeArea is not None:
        return safeArea.bounds
    return (base.a2dLeft, base.a2dRight, base.a2dBottom, base.a2dTop)


def install(base, platform=None, provider=None):
    if not isEnabled(base.config, platform):
        return None
    if provider is None:
        provider = ((lambda: androidFractions(base)) if MobilePlatform.isAndroid(platform)
                    else hostFractions)
    return SafeArea(base, provider, platform)


class SafeArea(DirectObject):

    def __init__(self, base, provider=hostFractions, platform=None):
        DirectObject.__init__(self)
        self.base = base
        self.provider = provider
        self.platform = platform
        self.insets = (0.0, 0.0, 0.0, 0.0)
        self.bounds = (base.a2dLeft, base.a2dRight, base.a2dBottom, base.a2dTop)
        # ShowBase only repositions the anchors when the aspect ratio changes;
        # the window event also catches insets that change on their own.
        self.accept('aspectRatioChanged', self.apply)
        self.accept('window-event', self.__handleWindowEvent)
        self.apply()

    def __handleWindowEvent(self, win):
        self.apply()

    def apply(self):
        base = self.base
        width = base.a2dRight - base.a2dLeft
        height = base.a2dTop - base.a2dBottom
        fractions = self.provider()
        if fractions is None:
            fractions = ((0.0, 0.0, 0.0, 0.0) if MobilePlatform.isAndroid(self.platform)
                         else fallbackFractions(width / height))
        top, left, bottom, right = [max(0.0, fraction) for fraction in fractions]
        self.insets = (top * height, left * width, bottom * height, right * width)
        safeLeft = base.a2dLeft + self.insets[1]
        safeRight = base.a2dRight - self.insets[3]
        safeBottom = base.a2dBottom + self.insets[2]
        safeTop = base.a2dTop - self.insets[0]
        self.bounds = (safeLeft, safeRight, safeBottom, safeTop)
        xs = {-1: safeLeft, 0: (safeLeft + safeRight) / 2.0, 1: safeRight}
        zs = {-1: safeBottom, 0: (safeBottom + safeTop) / 2.0, 1: safeTop}
        for name, xSide, zSide in ANCHORS:
            getattr(base, name).setPos(xs[xSide], 0, zs[zSide])

    def destroy(self):
        self.ignoreAll()
        base = self.base
        xs = {-1: base.a2dLeft, 0: 0, 1: base.a2dRight}
        zs = {-1: base.a2dBottom, 0: 0, 1: base.a2dTop}
        for name, xSide, zSide in ANCHORS:
            getattr(base, name).setPos(xs[xSide], 0, zs[zSide])
        self.insets = (0.0, 0.0, 0.0, 0.0)
        self.bounds = (base.a2dLeft, base.a2dRight, base.a2dBottom, base.a2dTop)
