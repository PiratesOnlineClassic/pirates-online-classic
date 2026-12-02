import os
import sys
import time
import ctypes

assert sys.platform == "ios"
assert ctypes.CDLL(None).pthread_main_np() == 1
print("PANDA_IOS_MAIN_THREAD_OK", flush=True)
cf = ctypes.CDLL("/System/Library/Frameworks/CoreFoundation.framework/CoreFoundation")
run_loop = cf.CFRunLoopRunInMode
run_loop.argtypes = [ctypes.c_void_p, ctypes.c_double, ctypes.c_bool]
run_loop.restype = ctypes.c_int
default_mode = ctypes.c_void_p.in_dll(cf, "kCFRunLoopDefaultMode")
from panda3d.core import CardMaker, loadPrcFileData

frameworks = os.path.join(os.path.dirname(sys.executable), "Frameworks")
loadPrcFileData("", "\n".join((
    "load-display pandagles2",
    f"plugin-path {frameworks}",
    "audio-library-name null",
    "window-type onscreen",
    "threading-model ",
    "framebuffer-srgb false",
    "notify-level-display debug",
)))

import panda3d.direct
import panda3d.fx
import panda3d.physics
from direct.showbase.ShowBase import ShowBase
from direct.distributed.PyDatagram import PyDatagram
from direct.interval.IntervalGlobal import Sequence
from direct.particles.ParticleEffect import ParticleEffect

print("PANDA_IOS_DIRECT_MODULES_OK", flush=True)
base = ShowBase()
assert base.win is not None
print("PANDA_IOS_WINDOW_OK", base.pipe.getInterfaceName(), flush=True)
base.setBackgroundColor(0.8, 0.05, 0.05, 1)
card = CardMaker("green-card")
card.setFrame(-0.5, 0.5, -0.5, 0.5)
node = base.render2d.attachNewNode(card.generate())
node.setColor(0, 1, 0, 1)
node.setLightOff()
node.setTwoSided(True)

for frame in range(400):
    base.taskMgr.step()
    run_loop(default_mode, 0.001, True)
    if frame == 30:
        print("PANDA_IOS_RENDER_READY", flush=True)
    time.sleep(0.05)

print("PANDA_IOS_RENDER_LOOP_COMPLETE", flush=True)
