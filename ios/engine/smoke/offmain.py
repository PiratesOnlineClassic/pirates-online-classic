import ctypes
import os
import sys

assert sys.platform == "ios"
assert ctypes.CDLL(None).pthread_main_np() == 0
from panda3d.core import loadPrcFileData
frameworks = os.path.join(os.path.dirname(sys.executable), "Frameworks")
loadPrcFileData("", "\n".join((
    "load-display pandagles2",
    f"plugin-path {frameworks}",
    "audio-library-name null",
    "window-type onscreen",
    "threading-model ",
    "notify-level-display debug",
)))
from direct.showbase.ShowBase import ShowBase
try:
    ShowBase()
except Exception as exc:
    assert "Could not open window" in str(exc), repr(exc)
    print("PANDA_IOS_OFFMAIN_REJECTED", str(exc), flush=True)
else:
    raise AssertionError("Off-main window creation unexpectedly succeeded")
