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
    # Rate (per second) at which a swiped-aside FPS camera's heading is handed
    # to the pirate once they move, so they walk where the camera looks.
    RECENTER_RATE = 6.0
    # Touches in this lower-left zone (fraction of screen width, height above
    # the screen's bottom edge) start a floating stick under the finger...
    MOVE_ZONE = (0.4, 1.2)
    MOVE_ZONE_RADIUS = 0.34
    # ...except on the chat button strip at the safe bottom-left corner.
    CHAT_BAR_ZONE = (0.25, 0.16)
    # HUD scale range the layout follows (Options > GUI scale).
    UI_SCALE_RANGE = (1.0, 1.3)
    # Stick outputs for (up, down, right, left): walking strafes sideways and
    # only the swipe camera turns; a ship's wheel and a cannon turn instead.
    WALK_INPUTS = ('forward', 'reverse', 'slideRight', 'slideLeft')
    STEER_INPUTS = ('forward', 'reverse', 'turnRight', 'turnLeft')
    STICK_INPUTS = frozenset(WALK_INPUTS + STEER_INPUTS)
    IDLE_COLOR = (0.12, 0.10, 0.07, 0.48)
    PRESSED_COLOR = (0.55, 0.39, 0.12, 0.75)
    BUTTON_EVENTS = {'action': 'control', 'use': 'shift', 'back': 'escape',
                     'chat': 'enter'}
    # Game state -> (mode family, visible controls). Gestures survive state
    # changes within a family (e.g. drawing a weapon while walking).
    MODES = {
        'LandRoam': ('walk', ('move', 'look', 'action', 'jump', 'use', 'back', 'chat')),
        'Battle': ('walk', ('move', 'look', 'action', 'jump', 'use', 'back', 'chat')),
        'LandTreasureRoam': ('walk', ('move', 'look', 'jump', 'use', 'back', 'chat')),
        'Emote': ('walk', ('move', 'look', 'jump', 'chat')),
        'WaterRoam': ('walk', ('move', 'look', 'use', 'chat')),
        'WaterTreasureRoam': ('walk', ('move', 'look', 'use', 'chat')),
        'ShipPilot': ('ship', ('move', 'look', 'jump', 'use', 'back', 'chat')),
        'Cannon': ('cannon', ('move', 'look', 'action', 'back', 'chat')),
    }
    ACTIVE_STATES = frozenset(MODES)
    ACTION_LABELS = {'LandRoam': 'DRAW', 'Battle': 'ATTACK', 'Cannon': 'FIRE'}
    # The engine also reports the first finger as mouse1, which attacks in
    # battle and fires a cannon; a bottom-most catcher swallows world clicks
    # there while every HUD widget above it still gets its taps.
    CATCH_WORLD_CLICKS = frozenset(('Battle', 'Cannon'))
    # Offsets from the safe-area bottom corners in aspect2d units at GUI
    # scale 1, kept >= 0.06 clear of the chat panel and chat button
    # (bottom-left), the gold/options/weapon row, journal and sea-chest icon
    # column (bottom-right), the radar (top-right) and, on 4:3 screens, the
    # bottom-center charge meter.
    AREAS = {
        'move': ('left', 0.40, 0.84, 0.16, ''),
        'action': ('right', -0.37, 0.69, 0.11, 'ACT'),
        'look': ('right', -0.37, 0.98, 0.10, 'LOOK'),
        'jump': ('right', -0.63, 0.42, 0.11, 'JUMP'),
        'use': ('right', -0.63, 0.68, 0.095, 'USE'),
        'back': ('right', -0.63, 0.94, 0.095, 'BACK'),
        'chat': ('right', -0.87, 0.97, 0.095, 'CHAT'),
    }

    def __init__(self, leftParent, rightParent, avatar, inputState=None):
        self.avatar = avatar
        self.inputState = inputState if inputState is not None else globalInputState
        self.pressedInputs = set()
        self.touches = {}
        self.swipeOrigins = {}
        self.active = False
        self.destroyed = False
        self.context = None
        self.state = None
        self.modeKey = None
        self.uiScale = 1.0
        self.visible = frozenset(self.AREAS)
        self.centers = {}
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
        self.worldCatcher = None
        aspect2d = getattr(base, 'aspect2d', None)
        if aspect2d is not None:
            # Sorted below every other aspect2d widget, so it only receives
            # touches that miss the HUD.
            self.worldCatcher = DirectFrame(
                parent=aspect2d, relief=None, state=DGG.NORMAL, suppressMouse=1,
                frameSize=(-10, 10, -10, 10), sortOrder=-1000)
            self.worldCatcher.hide()
        window = base.win
        self._layout(self._windowWidth(window), self._insets(), self._uiScale())
        self.stickCenter = self.centers['move']
        for event, handler in (('begin', self._begin), ('move', self._move),
                               ('end', self._end), ('cancel', self._end)):
            self.accept('poc-touch-' + event, handler)
        taskMgr.add(self._update, 'touch-controls-update')

    @staticmethod
    def _windowWidth(window):
        if window is None or window.getYSize() <= 0:
            return 0.0
        return 2.0 * window.getXSize() / window.getYSize()

    @staticmethod
    def _insets():
        # (top, left, bottom, right) in aspect2d units; the HUD anchors are
        # already moved in by these, the controls' Ns parents are not.
        insets = getattr(getattr(base, 'safeArea', None), 'insets', None)
        return tuple(insets) if insets else (0.0, 0.0, 0.0, 0.0)

    @classmethod
    def _uiScale(cls):
        # The HUD anchors carry the GUI scale; the controls' Ns parents don't.
        anchor = getattr(base, 'a2dBottomRight', None)
        scale = anchor.getSx() if anchor is not None else 1.0
        low, high = cls.UI_SCALE_RANGE
        return min(max(scale, low), high)

    def _layout(self, width, insets, uiScale=1.0):
        _, left, bottom, right = insets
        self.uiScale = uiScale
        for name, (side, x, z, _, _) in self.AREAS.items():
            # Offsets grow with the HUD so a larger HUD stays clear; the
            # discs keep their size.
            x, z = x * uiScale, bottom + z * uiScale
            cx = left + x if side == 'left' else width - right + x
            self.centers[name] = (cx, z)
            self.frames[name].setPos(cx if side == 'left' else cx - width, 0, z)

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
        if heading:
            # Turn the pirate toward the view; the camera rides on the pirate,
            # so the view itself does not move.
            step = heading if abs(heading) < 0.5 else heading * (1 - keep)
            self.avatar.setH(self.avatar.getH() + step)
            camera.setH(heading - step)
        pitch = camera.getP()
        camera.setP(0 if abs(pitch) < 0.5 else pitch * keep)

    def _syncState(self):
        game = self.avatar.gameFSM
        gui = self.avatar.guiMgr
        window = base.win
        state = game.state if game is not None else None
        mode = self.MODES.get(state)
        insets = self._insets()
        uiScale = self._uiScale()
        context = (mode[0] if mode else None,
                   window.getXSize() if window is not None else 0,
                   window.getYSize() if window is not None else 0, insets, uiScale)
        if self.context != context:
            self.context = context
            self._releaseAll()
            self._layout(self._windowWidth(window), insets, uiScale)
            self.stickCenter = self.centers['move']
        # The sea chest and social panel open over the right-hand buttons.
        panelOpen = gui is not None and (
            getattr(gui, 'seaChestActive', False)
            or not getattr(getattr(gui, 'socialPanel', None), 'isHidden', lambda: True)())
        if mode is not None and (state, panelOpen) != self.modeKey:
            self.modeKey = (state, panelOpen)
            self.state = state
            visible = mode[1]
            if panelOpen:
                visible = [name for name in visible if self.AREAS[name][0] == 'left']
            self._applyMode(state, visible)
        focus = PGItem.getFocusItem()
        widget = DirectGuiWidget.guiDict.get(focus.getId()) if focus is not None else None
        # PGItem keeps reporting a destroyed entry (e.g. the Make-a-Pirate
        # name field) as focused, so only a live, visible widget counts.
        keyboardFocus = (focus is not None and focus.getActive()
                         and widget is not None and not widget.isHidden())
        active = (not self.destroyed and game is not None and gui is not None
                  and state in self.ACTIVE_STATES and not game.isInTransition()
                  # ignoreAllKeys only blocks GUI hotkeys; the tutorial keeps
                  # it set while the player walks around.
                  and (gui.state == 'Interface'
                       # Manning a cannon parks the GUI in MouseLook.
                       or (gui.state == 'MouseLook' and state == 'Cannon'))
                  and not keyboardFocus and window is not None
                  and context[1] > 0 and context[2] > 0)
        if active:
            properties = window.getProperties()
            active = not properties.hasForeground() or properties.getForeground()
        self._setActive(active)
        return active

    def _applyMode(self, state, visible):
        self.visible = frozenset(visible)
        for pointer, touch in tuple(self.touches.items()):
            if touch[0] != 'swipe' and touch[0] not in self.visible:
                self._end(pointer, 0, 0)
        self.frames['action']['text'] = self.ACTION_LABELS.get(state, self.AREAS['action'][4])
        self.frames['look']['text'] = 'AIM' if state == 'Cannon' else self.AREAS['look'][4]
        self.frames['jump']['text'] = 'PORT' if state == 'ShipPilot' else self.AREAS['jump'][4]
        self.frames['use']['text'] = 'STBD' if state == 'ShipPilot' else self.AREAS['use'][4]
        self._showFrames()

    def _setActive(self, active):
        if active == self.active:
            return
        self.active = active
        if not active:
            self._releaseAll()
        self._showFrames()

    def _showFrames(self):
        for name, frame in self.frames.items():
            frame.show() if self.active and name in self.visible else frame.hide()
        if self.worldCatcher is not None:
            if self.active and self.state in self.CATCH_WORLD_CLICKS:
                self.worldCatcher.show()
            else:
                self.worldCatcher.hide()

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
        for name in self.visible:
            cx, cz = self.centers[name]
            radius = self.AREAS[name][3]
            # Match DirectGUI's rectangular mouse-suppression region.
            hitRadius = radius + self.HIT_SLOP
            if abs(px - cx) <= hitRadius and abs(pz - cz) <= hitRadius:
                distance = ((px - cx) ** 2 + (pz - cz) ** 2) / radius ** 2
                candidates.append((distance, name, cx, cz))
        held = {touch[0] for touch in self.touches.values()}
        _, left, bottom, _ = self.context[3]
        scale = self.uiScale
        moveX, moveZ = self.centers['move']
        inStickZone = math.hypot(px - moveX, pz - moveZ) <= self.MOVE_ZONE_RADIUS
        if (not candidates and inStickZone and 'move' in self.visible and 'move' not in held
                and px <= width * self.MOVE_ZONE[0] and pz <= self.MOVE_ZONE[1] * scale
                and not (px <= left + self.CHAT_BAR_ZONE[0] * scale
                         and pz <= bottom + self.CHAT_BAR_ZONE[1] * scale)):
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
            self.frames['move'].setPos(*self._framePos('move', cx, cz))
            self._moveStick(px - cx, pz - cz)
        elif name == 'jump':
            if self.state == 'ShipPilot':
                self._fireBroadside('port')
            else:
                self._setInput('jump', True)
        elif name == 'use' and self.state == 'ShipPilot':
            self._fireBroadside('starboard')
        elif name in self.BUTTON_EVENTS:
            messenger.send(self.BUTTON_EVENTS[name])

    def _fireBroadside(self, side):
        from pirates.uberdog.UberDogGlobals import InventoryType

        skill = (InventoryType.SailBroadsideLeft if side == 'port'
                 else InventoryType.SailBroadsideRight)
        self.avatar.guiMgr.combatTray.triggerSkillTraySkill(skill)

    def _framePos(self, name, cx, cz):
        if self.AREAS[name][0] == 'left':
            return cx, 0, cz
        return cx - self._windowWidth(base.win), 0, cz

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
                self.frames['move'].setPos(*self._framePos('move', cx, cz))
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
        family = self.context[0] if self.context else None
        names = self.WALK_INPUTS if family == 'walk' else self.STEER_INPUTS
        for name in self.STICK_INPUTS.difference(names):
            self._setInput(name, False)
        wasHeld = set(self.pressedInputs)
        # Directions are 8 sectors, so a roughly-forward push does not
        # strafe or turn, while a diagonal does both.
        for name, value in zip(names, (z, -z, x, -x)):
            share = 0.34 if name in self.pressedInputs else 0.42
            self._setInput(name, engaged and value > distance * share)
        if family == 'ship':
            # Like W/S at the helm: pushing ahead raises the sails (auto-sail)
            # and pulling back lowers them. Balanced press/release pairs keep
            # keyboard InputState watchers clean.
            for name, key in (('forward', 'arrow_up'), ('reverse', 'arrow_down')):
                if name in self.pressedInputs and name not in wasHeld:
                    messenger.send(key)
                    messenger.send(key + '-up')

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
            # Like right-drag on desktop: stop the ship camera snapping back
            # behind the ship while the player looks around.
            if getattr(camera, '_lockAtRear', False):
                camera._lockAtRear = False
            disable = getattr(camera, '_disableRotateToRear', None)
            if disable is not None:
                disable()
            camera.setRotation(camera.getRotation() - dx * 150)
        elif camera.getName() == 'Cannon':
            scale = base.win.getYSize() / 2.0
            camera.adjustAim(dx * scale, -dz * scale)

    def _endLook(self):
        camera = self.avatar.cameraFSM.getCurrentCamera()
        enable = getattr(camera, '_enableRotateToRear', None)
        if enable is not None and self.inputState.isSet('forward'):
            enable()

    def _end(self, pointer, x, y):
        touch = self.touches.pop(pointer, None)
        self.swipeOrigins.pop(pointer, None)
        if touch is None:
            return
        if touch[0] in ('swipe', 'look'):
            self._endLook()
        if touch[0] == 'swipe':
            return
        self.frames[touch[0]]['geom_color'] = self.IDLE_COLOR
        if touch[0] == 'move':
            self._moveStick(0, 0)
            self.stickCenter = self.centers['move']
            self.frames['move'].setPos(*self._framePos('move', *self.stickCenter))
        elif touch[0] == 'jump' and self.state != 'ShipPilot':
            self._setInput('jump', False)
        elif touch[0] in self.BUTTON_EVENTS and not (
                touch[0] == 'use' and self.state == 'ShipPilot'):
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
        if self.worldCatcher is not None:
            self.worldCatcher.destroy()
            self.worldCatcher = None
