"""Forgiving finger taps on DirectGUI items for the iOS touch build.

On iOS the primary finger is Panda pointer 0. During dataLoop,
MouseAndKeyboard turns its began/ended phases into mouse1 down/up at the
pointer position, and MouseWatcher presses the topmost region under it; a
PGButton only clicks if mouse1 is released while that region is still the
one under the pointer.

Just before dataLoop this resolves a new primary touch that misses every GUI
region to the closest live, clickable DirectGUI item within RADIUS, and for
that dataLoop pass only offsets the MouseWatcher's frame so the touch maps
onto the item. While the finger stays down, and on release, the offset is
reapplied whenever the finger is within RADIUS of the pressed item, so
small drifts still click. Regions, item frames and the pointer are never
changed, and the offset is removed right after dataLoop.
"""

import math
import sys

from direct.directnotify import DirectNotifyGlobal
from direct.gui.DirectGuiBase import DirectGuiWidget
from panda3d.core import LVecBase4, PGButton, PGEntry, Point3

CLICKABLE_ITEMS = (PGButton, PGEntry)
# Probe points are pulled this far inside an item so they are not lost to
# rounding on its exact edge.
EDGE_INSET = 1e-4


def shouldEnableTouchTapAssist(config, platform=None):
    if platform is None:
        platform = sys.platform
    return platform == 'ios' and config.GetBool('want-touch-tap-assist', True)


def install(showBase, platform=None):
    if not shouldEnableTouchTapAssist(showBase.config, platform):
        return None
    assist = TouchTapAssist(
        lambda: showBase.mouseWatcherNode, lambda: showBase.win,
        radius=showBase.config.GetFloat('touch-tap-radius', TouchTapAssist.RADIUS),
        touchControls=lambda: getattr(getattr(showBase, 'localAvatar', None),
                                      'touchControls', None))
    assist.start(showBase.taskMgr)
    return assist


def _contains(rect, point):
    return rect[0] <= point[0] <= rect[1] and rect[2] <= point[1] <= rect[3]


def _within(inner, outer):
    return (inner[0] >= outer[0] - EDGE_INSET and inner[1] <= outer[1] + EDGE_INSET
            and inner[2] >= outer[2] - EDGE_INSET and inner[3] <= outer[3] + EDGE_INSET)


class TouchTapAssist:
    notify = DirectNotifyGlobal.directNotify.newCategory('TouchTapAssist')
    # aspect2d units (about 4mm on a phone held in landscape).
    RADIUS = 0.06
    # ShowBase's dataLoop runs at sort -50.
    PRE_SORT = -51
    POST_SORT = -49

    def __init__(self, watcher, window, radius=RADIUS, widgets=None, touchControls=None):
        self.getWatcher = watcher
        self.getWindow = window
        self.radius = radius
        self.widgets = DirectGuiWidget.guiDict if widgets is None else widgets
        self.getTouchControls = touchControls or (lambda: None)
        self.target = None
        self.down = False
        self.lastPosition = None
        self.restore = None
        self.taskMgr = None

    def start(self, taskMgr):
        self.taskMgr = taskMgr
        taskMgr.add(self._preTask, 'touchTapAssist-pre', sort=self.PRE_SORT)
        taskMgr.add(self._postTask, 'touchTapAssist-post', sort=self.POST_SORT)

    def stop(self):
        self.postDataLoop()
        self.target = None
        if self.taskMgr is not None:
            self.taskMgr.remove('touchTapAssist-pre')
            self.taskMgr.remove('touchTapAssist-post')
            self.taskMgr = None

    def _preTask(self, task):
        try:
            self.preDataLoop()
        except Exception:
            # Never let tap assistance take down the frame loop.
            self.notify.warning('disabled after an error', exc_info=True)
            self.stop()
            return task.done
        return task.cont

    def _postTask(self, task):
        self.postDataLoop()
        return task.cont

    def preDataLoop(self):
        self.postDataLoop()
        watcher, window = self.getWatcher(), self.getWindow()
        if watcher is None or window is None:
            self.target = None
            return
        width, height = window.getXSize(), window.getYSize()
        if width <= 0 or height <= 0:
            return
        pointer = window.getPointer(0)
        position = (pointer.getX(), pointer.getY())
        # Only the property is published for PointerData's pressure.
        down = pointer.pressure > 0
        # A tap shorter than one UIKit pump only shows up as a moved pointer.
        began = not self.down and (down or (self.lastPosition is not None
                                            and position != self.lastPosition))
        self.down = down
        self.lastPosition = position
        pos = (2.0 * position[0] / width - 1.0, 1.0 - 2.0 * position[1] / height)
        aspect = float(width) / height
        if began:
            self.target = self.resolve(watcher, pos, aspect)
        target = self.target
        if not down:
            self.target = None
        if target is not None:
            self._offsetOnto(watcher, target, pos, aspect)

    def postDataLoop(self):
        if self.restore is not None:
            watcher, frame = self.restore
            self.restore = None
            watcher.setFrame(frame)

    def resolve(self, watcher, pos, aspect):
        """Returns the clickable widget a touch at render2d pos should press,
        the item directly under it if that is clickable, else None."""
        frame = watcher.getFrame()
        point = self._toFrame(frame, pos)
        items = self._liveItems()
        container = None
        hit = watcher.getOverRegion(pos[0], pos[1])
        if hit is not None:
            owner = self._owner(hit, point, items)
            if owner is None:
                # Not DirectGUI (nametags, chat balloons, ...); leave it alone.
                return None
            if isinstance(owner.guiItem, CLICKABLE_ITEMS):
                return owner
            # Only reach buttons inside a panel the finger landed on, never
            # through an unrelated overlay or an on-screen touch control.
            container = owner
        elif self._claimedByTouchControls(pos, aspect):
            return None
        best = None
        for widget, rect in items:
            if not isinstance(widget.guiItem, CLICKABLE_ITEMS):
                continue
            if container is not None and not container.isAncestorOf(widget):
                continue
            probe, distance = self._closest(rect, point, aspect)
            if distance > self.radius:
                continue
            region = watcher.getOverRegion(*self._toPos(frame, probe))
            # The probe must reach this very item: not hidden behind another
            # region, clipped away (scrolled frames) or covered by a child.
            if (region is None or not _within(region.getFrame(), rect)
                    or self._owner(region, probe, items) is not widget):
                continue
            key = (distance, -region.getSort())
            if best is None or key < best[0]:
                best = (key, widget)
        return best[1] if best is not None else None

    def _offsetOnto(self, watcher, widget, pos, aspect):
        if (widget.isEmpty() or widget.isHidden()
                or not widget.guiItem.getActive()):
            return
        rect = self._rect(widget)
        if rect is None:
            return
        frame = watcher.getFrame()
        point = self._toFrame(frame, pos)
        probe, distance = self._closest(rect, point, aspect)
        if distance == 0 or distance > self.radius:
            return
        region = watcher.getOverRegion(*self._toPos(frame, probe))
        if region is None or not _within(region.getFrame(), rect):
            return
        dx, dy = probe[0] - point[0], probe[1] - point[1]
        self.restore = (watcher, LVecBase4(frame))
        watcher.setFrame(frame[0] + dx, frame[1] + dx, frame[2] + dy, frame[3] + dy)

    def _claimedByTouchControls(self, pos, aspect):
        controls = self.getTouchControls()
        zone = getattr(controls, 'MOVE_ZONE', None)
        if not getattr(controls, 'active', False) or zone is None:
            return False
        # TouchControls' own coordinates: aspect2d units from the bottom-left.
        return (pos[0] + 1.0) * aspect <= 2.0 * aspect * zone[0] and pos[1] + 1.0 <= zone[1]

    def _liveItems(self):
        items = []
        for widget in list(self.widgets.values()):
            item = getattr(widget, 'guiItem', None)
            if (item is None or widget.isEmpty() or not item.getActive()
                    or widget.isHidden()):
                continue
            rect = self._rect(widget)
            if rect is not None:
                items.append((widget, rect))
        return items

    @staticmethod
    def _rect(widget):
        """The item's frame in render2d, as PGItem computes its region."""
        item = widget.guiItem
        if not item.hasFrame():
            return None
        frame = item.getFrame()
        top = widget.getTop()
        xs, zs = [], []
        for x in (frame[0], frame[1]):
            for z in (frame[2], frame[3]):
                corner = top.getRelativePoint(widget, Point3(x, 0, z))
                xs.append(corner[0])
                zs.append(corner[2])
        rect = (min(xs), max(xs), min(zs), max(zs))
        if rect[1] <= rect[0] or rect[3] <= rect[2]:
            return None
        return rect

    @staticmethod
    def _owner(region, point, items):
        """The smallest live widget whose frame holds this region at point."""
        regionFrame = region.getFrame()
        best = None
        for widget, rect in items:
            if _contains(rect, point) and _within(regionFrame, rect):
                area = (rect[1] - rect[0]) * (rect[3] - rect[2])
                if best is None or area < best[0]:
                    best = (area, widget)
        return best[1] if best is not None else None

    @staticmethod
    def _closest(rect, point, aspect):
        insetX = min(EDGE_INSET, (rect[1] - rect[0]) / 2.0)
        insetY = min(EDGE_INSET, (rect[3] - rect[2]) / 2.0)
        if _contains(rect, point):
            return point, 0.0
        probe = (min(max(point[0], rect[0] + insetX), rect[1] - insetX),
                 min(max(point[1], rect[2] + insetY), rect[3] - insetY))
        distance = math.hypot((probe[0] - point[0]) * aspect, probe[1] - point[1])
        return probe, distance

    @staticmethod
    def _toFrame(frame, pos):
        return ((pos[0] + 1.0) * 0.5 * (frame[1] - frame[0]) + frame[0],
                (pos[1] + 1.0) * 0.5 * (frame[3] - frame[2]) + frame[2])

    @staticmethod
    def _toPos(frame, point):
        return (2.0 * (point[0] - frame[0]) / (frame[1] - frame[0]) - 1.0,
                2.0 * (point[1] - frame[2]) / (frame[3] - frame[2]) - 1.0)
