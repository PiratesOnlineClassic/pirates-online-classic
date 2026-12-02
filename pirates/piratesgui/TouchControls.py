import math
import sys

from direct.gui import DirectGuiGlobals as DGG
from direct.gui.DirectGui import DirectFrame
from direct.gui.DirectGuiBase import DirectGuiWidget
from direct.showbase.DirectObject import DirectObject
from direct.showbase.InputStateGlobal import inputState as globalInputState
from direct.showbase.MessengerGlobal import messenger
from direct.showbase.PythonUtil import reduceAngle
from panda3d.core import (ClockObject, Geom, GeomNode, GeomTriangles, GeomVertexData,
                          GeomVertexFormat, GeomVertexWriter, NodePath, PGItem,
                          TextNode, TransparencyAttrib)


def shouldEnableTouchControls(config, platform=None):
    if platform is None:
        platform = sys.platform
    return platform == 'ios' and config.GetBool('want-touch-controls', True)


def _disc():
    vertices = GeomVertexData('touch-control', GeomVertexFormat.getV3(), Geom.UHStatic)
    writer = GeomVertexWriter(vertices, 'vertex')
    writer.addData3(0, 0, 0)
    for index in range(33):
        angle = 2 * math.pi * index / 32
        writer.addData3(math.cos(angle), 0, math.sin(angle))
    triangles = GeomTriangles(Geom.UHStatic)
    for index in range(32):
        triangles.addVertices(0, index + 1, index + 2)
    geom = Geom(vertices)
    geom.addPrimitive(triangles)
    node = GeomNode('touch-control')
    node.addGeom(geom)
    return NodePath(node)


class TouchControls(DirectObject):
    INPUT_SOURCE = 'touch-controls'
    HIT_SLOP = 0.025
    # Distance a touch outside the controls must travel before it turns the
    # camera, so taps on the world or GUI still act as plain clicks.
    SWIPE_SLOP = 0.02
    # Rate (per second) at which a swiped-aside FPS camera eases back behind
    # the pirate once they move.
    RECENTER_RATE = 6.0
    # Touches in this lower-left zone (fraction of screen width, aspect2d
    # height) start a floating stick centered under the finger.
    MOVE_ZONE = (0.4, 0.9)
    STICK_INPUTS = frozenset(('forward', 'reverse', 'turnLeft', 'turnRight'))
    IDLE_COLOR = (0.12, 0.10, 0.07, 0.48)
    PRESSED_COLOR = (0.55, 0.39, 0.12, 0.75)
    BUTTON_EVENTS = {'action': 'control', 'use': 'shift', 'back': 'escape',
                     'chat': 'enter'}
    ACTIVE_STATES = frozenset(('LandRoam', 'WaterRoam', 'WaterTreasureRoam',
                               'Battle', 'ShipPilot', 'Cannon'))
    # Positions are measured from the bottom corners in aspect2d coordinates.
    AREAS = {
        'move': ('left', 0.38, 0.40, 0.16, ''),
        'action': ('right', -0.15, 0.29, 0.09, 'ACT'),
        'jump': ('right', -0.15, 0.49, 0.09, 'JUMP'),
        'look': ('right', -0.15, 0.70, 0.10, 'LOOK'),
        'use': ('right', -0.38, 0.29, 0.08, 'USE'),
        'back': ('right', -0.38, 0.49, 0.08, 'BACK'),
        'chat': ('right', -0.38, 0.70, 0.08, 'CHAT'),
    }

    def __init__(self, leftParent, rightParent, avatar, inputState=None):
        self.avatar = avatar
        self.inputState = inputState if inputState is not None else globalInputState
        self.pressedInputs = set()
        self.touches = {}
        self.swipeOrigins = {}
        self.stickCenter = self.AREAS['move'][1:3]
        self.active = False
        self.destroyed = False
        self.context = None
        self.frames = {}
        disc = _disc()
        for name, (side, x, z, radius, label) in self.AREAS.items():
            hitRadius = radius + self.HIT_SLOP
            self.frames[name] = DirectFrame(
                parent=leftParent if side == 'left' else rightParent,
                relief=None, state=DGG.NORMAL, suppressMouse=1,
                frameSize=(-hitRadius, hitRadius, -hitRadius, hitRadius),
                geom=disc, geom_scale=radius, geom_color=self.IDLE_COLOR,
                text=label, text_align=TextNode.ACenter,
                text_fg=(1, 0.93, 0.76, 0.9), text_scale=0.034,
                text_pos=(0, -0.012), pos=(x, 0, z))
            self.frames[name].setTransparency(TransparencyAttrib.MAlpha)
            self.frames[name].hide()
        self.stick = DirectFrame(
            parent=self.frames['move'], relief=None, state=DGG.DISABLED,
            geom=disc, geom_scale=0.045, geom_color=(1, 0.93, 0.76, 0.75))
        self.stick.setTransparency(TransparencyAttrib.MAlpha)
        for event, handler in (('begin', self._begin), ('move', self._move),
                               ('end', self._end), ('cancel', self._end)):
            self.accept('poc-touch-' + event, handler)
        taskMgr.add(self._update, 'touch-controls-update')

    def _update(self, task):
        if self._syncState():
            self._recenterCamera(ClockObject.getGlobalClock().getDt())
        return task.cont

    def _recenterCamera(self, dt):
        camera = self.avatar.cameraFSM.getCurrentCamera()
        if (camera is None or camera.getName() != 'FPS' or camera.baseH
                or not camera.isSubjectMoving()):
            return
        keep = math.exp(-self.RECENTER_RATE * dt)
        heading = reduceAngle(camera.getH())
        camera.setH(0 if abs(heading) < 0.5 else heading * keep)
        pitch = camera.getP()
        camera.setP(0 if abs(pitch) < 0.5 else pitch * keep)

    def _syncState(self):
        game = self.avatar.gameFSM
        gui = self.avatar.guiMgr
        window = base.win
        context = (game.state if game is not None else None,
                   window.getXSize() if window is not None else 0,
                   window.getYSize() if window is not None else 0)
        if self.context != context:
            self.context = context
            self._releaseAll()
        focus = PGItem.getFocusItem()
        widget = DirectGuiWidget.guiDict.get(focus.getId()) if focus is not None else None
        # PGItem keeps reporting a destroyed entry (e.g. the Make-a-Pirate
        # name field) as focused, so only a live, visible widget counts.
        keyboardFocus = (focus is not None and focus.getActive()
                         and widget is not None and not widget.isHidden())
        active = (not self.destroyed and game is not None and gui is not None
                  and game.state in self.ACTIVE_STATES and not game.isInTransition()
                  # ignoreAllKeys only blocks GUI hotkeys; the tutorial keeps
                  # it set while the player walks around.
                  and gui.state == 'Interface'
                  and not keyboardFocus and window is not None
                  and context[1] > 0 and context[2] > 0)
        if active:
            properties = window.getProperties()
            active = not properties.hasForeground() or properties.getForeground()
        self._setActive(active)
        return active

    def _setActive(self, active):
        if active == self.active:
            return
        self.active = active
        if not active:
            self._releaseAll()
        for frame in self.frames.values():
            frame.show() if active else frame.hide()

    def _coordinates(self, x, y):
        width, height = base.win.getXSize(), base.win.getYSize()
        if width <= 0 or height <= 0:
            return None
        return 2.0 * x / height, 2.0 - 2.0 * y / height, 2.0 * width / height

    def _begin(self, pointer, x, y):
        if not self._syncState() or pointer in self.touches:
            return
        coordinates = self._coordinates(x, y)
        if coordinates is None:
            return
        px, pz, width = coordinates
        candidates = []
        for name, (side, cx, cz, radius, _) in self.AREAS.items():
            cx = cx if side == 'left' else width + cx
            # Match DirectGUI's rectangular mouse-suppression region.
            hitRadius = radius + self.HIT_SLOP
            if abs(px - cx) <= hitRadius and abs(pz - cz) <= hitRadius:
                distance = ((px - cx) ** 2 + (pz - cz) ** 2) / radius ** 2
                candidates.append((distance, name, cx, cz))
        held = {touch[0] for touch in self.touches.values()}
        if (not candidates and 'move' not in held
                and px <= width * self.MOVE_ZONE[0] and pz <= self.MOVE_ZONE[1]):
            candidates = [(0, 'move', px, pz)]
        if not candidates:
            if 'swipe' not in held:
                self.touches[pointer] = ('swipe', px, pz)
                self.swipeOrigins[pointer] = (px, pz)
            return
        _, name, cx, cz = min(candidates)
        if name in held:
            return
        self.touches[pointer] = (name, px, pz)
        self.frames[name]['geom_color'] = self.PRESSED_COLOR
        if name == 'move':
            self.stickCenter = (cx, cz)
            self.frames['move'].setPos(cx, 0, cz)
            self._moveStick(px - cx, pz - cz)
        elif name == 'jump':
            self._setInput('jump', True)
        elif name in self.BUTTON_EVENTS:
            messenger.send(self.BUTTON_EVENTS[name])

    def _move(self, pointer, x, y):
        if not self._syncState():
            return
        touch = self.touches.get(pointer)
        coordinates = self._coordinates(x, y)
        if touch is None or coordinates is None:
            return
        name, oldX, oldZ = touch
        px, pz, _ = coordinates
        if name == 'swipe' and pointer in self.swipeOrigins:
            originX, originZ = self.swipeOrigins[pointer]
            if math.hypot(px - originX, pz - originZ) < self.SWIPE_SLOP:
                return
            # Start turning from here so crossing the slop does not jump.
            del self.swipeOrigins[pointer]
            self.touches[pointer] = (name, px, pz)
            return
        self.touches[pointer] = (name, px, pz)
        if name == 'move':
            cx, cz = self.stickCenter
            radius = self.AREAS['move'][3]
            distance = math.hypot(px - cx, pz - cz)
            if distance > radius:
                # Drag the stick base along so the finger stays on its rim.
                pull = 1 - radius / distance
                cx, cz = cx + (px - cx) * pull, cz + (pz - cz) * pull
                self.stickCenter = (cx, cz)
                self.frames['move'].setPos(cx, 0, cz)
            self._moveStick(px - cx, pz - cz)
        elif name in ('look', 'swipe'):
            self._look(px - oldX, pz - oldZ)

    def _moveStick(self, x, z):
        radius = self.AREAS['move'][3]
        distance = math.hypot(x, z)
        scale = radius / max(radius, distance)
        self.stick.setPos(x * scale, 0, z * scale)
        held = self.pressedInputs & self.STICK_INPUTS
        engaged = distance > radius * (0.15 if held else 0.22)
        # Directions are 8 sectors, so a roughly-forward push does not turn.
        for name, value in (('forward', z), ('reverse', -z),
                            ('turnRight', x), ('turnLeft', -x)):
            share = 0.34 if name in self.pressedInputs else 0.42
            self._setInput(name, engaged and value > distance * share)

    def _setInput(self, name, active):
        if active and name not in self.pressedInputs:
            self.pressedInputs.add(name)
            self.inputState.set(name, True, self.INPUT_SOURCE)
        elif not active and name in self.pressedInputs:
            self.pressedInputs.remove(name)
            self.inputState.set(name, False, self.INPUT_SOURCE)

    def _look(self, dx, dz):
        camera = self.avatar.cameraFSM.getCurrentCamera()
        if camera is None:
            return
        if camera.getName() == 'FPS':
            subject = self.avatar if camera.isSubjectMoving() or camera.isWeaponEquipped() else camera
            # Touch only turns the camera; vertical tilt is left level.
            subject.setH(subject, -dx * 150)
            if camera.baseH:
                messenger.send('pistolMoved')
                camera._checkHBounds(subject)
        elif camera.getName() == 'Orbit':
            camera.setRotation(camera.getRotation() - dx * 150)
        elif camera.getName() == 'Cannon':
            scale = base.win.getYSize() / 2.0
            camera.adjustAim(dx * scale, -dz * scale)

    def _end(self, pointer, x, y):
        touch = self.touches.pop(pointer, None)
        self.swipeOrigins.pop(pointer, None)
        if touch is None or touch[0] == 'swipe':
            return
        self.frames[touch[0]]['geom_color'] = self.IDLE_COLOR
        if touch[0] == 'move':
            self._moveStick(0, 0)
            _, cx, cz, _, _ = self.AREAS['move']
            self.stickCenter = (cx, cz)
            self.frames['move'].setPos(cx, 0, cz)
        elif touch[0] == 'jump':
            self._setInput('jump', False)
        elif touch[0] in self.BUTTON_EVENTS:
            messenger.send(self.BUTTON_EVENTS[touch[0]] + '-up')

    def _releaseAll(self):
        for pointer in tuple(self.touches):
            self._end(pointer, 0, 0)
        for name in tuple(self.pressedInputs):
            self._setInput(name, False)

    def destroy(self):
        if self.destroyed:
            return
        self.destroyed = True
        self._releaseAll()
        self.ignoreAll()
        taskMgr.remove('touch-controls-update')
        for frame in self.frames.values():
            frame.destroy()
        self.frames.clear()
