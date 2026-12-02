import sys

from direct.gui import DirectGuiGlobals as DGG
from direct.gui.DirectGui import DirectButton
from direct.showbase.InputStateGlobal import inputState as globalInputState
from direct.showbase.MessengerGlobal import messenger
from panda3d.core import TextNode


def shouldEnableTouchControls(config, platform=None):
    if platform is None:
        platform = sys.platform
    return platform == 'ios' and config.GetBool('want-touch-controls', 0)


class TouchControls:
    INPUT_SOURCE = 'touch-controls'
    BUTTON_FRAME = (-0.12, 0.12, -0.12, 0.12)
    BUTTON_COLOR = (0.08, 0.08, 0.08, 0.7)

    def __init__(self, leftParent, rightParent, inputState=None):
        self.inputState = inputState if inputState is not None else globalInputState
        self.buttons = []
        self.pressedInputs = set()

        for label, inputName, x, z in (
                ('UP', 'forward', 0.45, 0.49),
                ('LEFT', 'turnLeft', 0.19, 0.25),
                ('DOWN', 'reverse', 0.45, 0.25),
                ('RIGHT', 'turnRight', 0.71, 0.25)):
            self._makeHoldButton(leftParent, label, inputName, (x, 0, z))

        self._makeHoldButton(rightParent, 'JUMP', 'jump', (-0.48, 0, 0.55))
        self._makeActionButton(rightParent, 'ACT', (-0.48, 0, 0.25))

    def _newButton(self, parent, label, pos, **options):
        button = DirectButton(
            parent=parent,
            relief=DGG.FLAT,
            frameSize=self.BUTTON_FRAME,
            frameColor=self.BUTTON_COLOR,
            text=label,
            text_align=TextNode.ACenter,
            text_fg=(1, 1, 1, 1),
            text_scale=0.045,
            textMayChange=0,
            pressEffect=0,
            rolloverSound=None,
            clickSound=None,
            pos=pos,
            **options)
        self.buttons.append(button)
        return button

    def _makeHoldButton(self, parent, label, inputName, pos):
        button = self._newButton(parent, label, pos)
        button.bind(DGG.B1PRESS, self._pressInput, [inputName])
        button.bind(DGG.B1RELEASE, self._releaseInput, [inputName])
        button.bind(DGG.WITHOUT, self._releaseInput, [inputName])

    def _makeActionButton(self, parent, label, pos):
        self._newButton(parent, label, pos, command=self._sendAction)

    def _pressInput(self, inputName, event):
        if inputName not in self.pressedInputs:
            self.pressedInputs.add(inputName)
            self.inputState.set(inputName, True, self.INPUT_SOURCE)

    def _releaseInput(self, inputName, event):
        if inputName in self.pressedInputs:
            self.pressedInputs.remove(inputName)
            self.inputState.set(inputName, False, self.INPUT_SOURCE)

    def _sendAction(self):
        messenger.send('mouse1')

    def destroy(self):
        for inputName in tuple(self.pressedInputs):
            self._releaseInput(inputName, None)
        for button in self.buttons:
            button.destroy()
        self.buttons = []
