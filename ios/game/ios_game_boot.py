"""iOS host: runs the game, signing in through the website for live builds."""

import builtins
import ctypes
import importlib.util
import json
import os
import shutil
import sys
import time

root = os.environ["POC_IOS_APP_RESOURCES"]
app = os.path.join(root, "app")
packages = os.path.join(root, "app_packages")
bundle_game = os.path.join(app, "game")
documents = os.path.join(os.path.expanduser("~"), "Documents")
game_dir = os.path.join(documents, "PiratesOnlineClassic")
resources_dir = os.path.join(app, "resources")
with open(os.path.join(bundle_game, "ios_client.json")) as stream:
    client_config = json.load(stream)
server = client_config["server"]
username = client_config.get("username", "")
website = client_config.get("website")

os.makedirs(game_dir, exist_ok=True)
shutil.copytree(os.path.join(bundle_game, "config"), os.path.join(game_dir, "config"), dirs_exist_ok=True)
os.makedirs(os.path.join(game_dir, "build"), exist_ok=True)
shutil.copy2(os.path.join(bundle_game, "build", "client_main.py"), os.path.join(game_dir, "build", "client_main.py"))
open(os.path.join(game_dir, "config", "personal.prc"), "w").close()
sys.path.insert(0, app)
from ios_game_log import GameLog, InputTrace

game_log = GameLog(os.path.join(game_dir, "logs"))
if os.environ.get("POC_IOS_CONSOLE_OUTPUT") != "1":
    game_log.capture_output()


def replace_link(path, target):
    if os.path.lexists(path):
        if not os.path.islink(path):
            raise RuntimeError("Refusing to replace non-symlink: " + path)
        os.unlink(path)
    os.symlink(target, path)


for name in ("pirates", "otp", "libotp", "libpirates", "astron"):
    replace_link(os.path.join(game_dir, name), os.path.join(bundle_game, name))
replace_link(os.path.join(documents, "resources"), resources_dir)

os.environ["PANDA_PRC_DIR"] = os.path.join(packages, "panda3d", "etc", "panda3d")
os.environ["POC_GAME_DIR"] = game_dir
os.environ["POC_USERNAME"] = username
os.environ["POC_GAMESERVER"] = server
os.environ.pop("POC_TOKEN", None)
os.chdir(game_dir)
sys.path.insert(0, game_dir)
sys.path.insert(0, packages)

import requests
from panda3d import core
from panda3d.core import loadPrcFileData

if not getattr(requests, "__version__", None) or not hasattr(requests, "Session"):
    raise RuntimeError("A real requests package is required")
loadPrcFileData("ios-simulator-development", "threading-model \nverify-ssl 1")
if core.HTTPClient().getVerifySsl() != core.HTTPClient.VS_normal:
    raise RuntimeError("Panda HTTPS verification is not enabled")
print("IOS_GAME_REAL_HTTP", requests.__version__, "verify_ssl", core.HTTPClient().getVerifySsl(), flush=True)

if website:
    import ios_game_login

    prompt, open_url = ios_game_login.native_prompt()
    ios_game_login.check_for_update(ios_game_login.website_info(requests, website + "/api/ios/info"),
                                    ios_game_login.native_alert(), open_url, client_config["version"])
    remembered = os.path.join(game_dir, "login.json")
    reply = ios_game_login.sign_in(
        prompt,
        ios_game_login.website_post(requests, website + "/api/launcher/login", client_config["version"]),
        open_url, website + "/account/register", ios_game_login.remembered_username(remembered))
    username = reply["username"]
    server = reply.get("gameserver") or server
    ios_game_login.remember_username(remembered, username)
    os.environ["POC_USERNAME"] = username
    os.environ["POC_TOKEN"] = reply["token"]
    os.environ["POC_GAMESERVER"] = server
    print("IOS_GAME_SIGNED_IN", flush=True)

if os.environ.get("POC_IOS_TRACE_LOGIN") == "1":
    def trace_login(frame, event, argument):
        if event != "call":
            return
        module = frame.f_globals.get("__name__")
        name = frame.f_code.co_name
        if (module, name) in {
            ("otp.distributed.OTPClientRepository", "enterConnect"),
            ("otp.distributed.OTPClientRepository", "_sendHello"),
            ("otp.distributed.OTPClientRepository", "enterLogin"),
            ("pirates.uberdog.ClientServicesManager", "performLogin"),
            ("pirates.uberdog.ClientServicesManager", "acceptLogin"),
            ("otp.distributed.OTPClientRepository", "enterWaitForAvatarList"),
        }:
            print("IOS_GAME_STAGE", module, name, flush=True)
            if name == "enterWaitForAvatarList":
                sys.setprofile(None)

    sys.setprofile(trace_login)

import panda3d.direct
import panda3d.fx
import panda3d.physics
import direct

if ctypes.CDLL(None).pthread_main_np() != 1:
    raise RuntimeError("The Panda iOS renderer requires the UIKit main thread")
print("IOS_GAME_UIKIT_MAIN_THREAD_OK", flush=True)
cf = ctypes.CDLL("/System/Library/Frameworks/CoreFoundation.framework/CoreFoundation")
run_loop = cf.CFRunLoopRunInMode
run_loop.argtypes = [ctypes.c_void_p, ctypes.c_double, ctypes.c_bool]
run_loop.restype = ctypes.c_int
default_mode = ctypes.c_void_p.in_dll(cf, "kCFRunLoopDefaultMode")

from direct.task.Task import TaskManager
from ios_game_lifecycle import pump_until_active
from ios_game_keyboard import create_bridge

keyboard_bridge = create_bridge()

application_is_active = ctypes.CDLL(None).POCIOSApplicationIsActive
application_is_active.argtypes = []
application_is_active.restype = ctypes.c_int


input_trace = None


def is_active():
    if application_is_active():
        return True
    game_log.pause()
    return False


def pump_uikit(self, frame_start_time, next_task_time):
    global input_trace
    game_log.heartbeat()
    if input_trace is None and getattr(builtins, "base", None) is not None:
        from direct.showbase.InputStateGlobal import inputState
        input_trace = InputTrace(game_log, builtins.base, inputState)
    if input_trace is not None:
        input_trace.tick()
    keyboard_bridge.tick()
    pump_until_active(
        lambda duration: run_loop(default_mode, duration, True),
        is_active,
        time.sleep,
    )


TaskManager.doYield = pump_uikit
path = os.path.join(game_dir, "build", "client_main.py")
spec = importlib.util.spec_from_file_location("poc_ios_client_main", path)
client_main = importlib.util.module_from_spec(spec)
spec.loader.exec_module(client_main)
client_main.has_console = lambda: True
sys.argv = [path, "--game-dir", game_dir, "--username", username, "--server", server]
print("IOS_GAME_ENTRYPOINT_START", flush=True)
try:
    client_main.main()
except BaseException:
    game_log.exception("client_main")
    raise
finally:
    game_log.write("client_main returned")
