"""Signs the iOS app in through the website, the same way the desktop launcher does."""

import ctypes
import json
import os

TITLE = "Pirates Online Classic"
WELCOME = "Sign in with your Pirates Online Classic account."


def sign_in(prompt, post, open_url, register_url, username=""):
    """Ask until the website accepts the player; returns its login reply.

    prompt(message, username) -> {"action": "login", "username", "password"}
    or {"action": "register"}; post(username, password) -> reply dict.
    """
    message = WELCOME
    while True:
        answer = prompt(message, username)
        if answer.get("action") == "register":
            open_url(register_url)
            message = "Create your account on the website, then sign in here."
            continue
        username = answer.get("username", "").strip()
        password = answer.get("password", "")
        if not username or not password:
            message = "Enter your username and password."
            continue
        try:
            reply = post(username, password)
        except Exception:
            message = "Could not reach the Pirates Online Classic servers. Check your connection and try again."
            continue
        if reply.get("success") and reply.get("username") and reply.get("token"):
            return reply
        message = reply.get("reason") or "Signing in failed, please try again."


def version_tuple(version):
    try:
        return tuple(int(part) for part in str(version).strip().split("."))
    except ValueError:
        return None


def check_for_update(fetch, alert, open_url, version):
    """Offer the website's newer build; returns only when this build may keep running.

    fetch() -> /api/ios/info; alert(title, message, buttons) -> index tapped.
    """
    try:
        info = fetch()
    except Exception:
        return
    current = version_tuple(version)
    latest = version_tuple(info.get("version", ""))
    minimum = version_tuple(info.get("minimumVersion", ""))
    install = info.get("pageUrl") or info.get("installUrl", "")
    if current is None or not install:
        return
    required = minimum is not None and current < minimum
    if not required and (latest is None or latest <= current):
        return
    shown = info.get("version") or "a newer version"
    while True:
        if required:
            alert("Update Required", f"Version {shown} is required to keep playing. Tap Update "
                  "to open the install options.", ["Update"])
        elif alert("Update Available", f"Version {shown} is ready. Tap Update to open the "
                   "install options.", ["Update", "Later"]) == 1:
            return
        open_url(install)
        if not required:
            return


def native_alert():
    function = ctypes.CDLL(None).POCIOSAlert
    function.argtypes = [ctypes.c_char_p, ctypes.c_char_p, ctypes.c_char_p]
    function.restype = ctypes.c_int

    def alert(title, message, buttons):
        return function(title.encode(), message.encode(), json.dumps(buttons).encode())

    return alert


def website_info(requests, url):
    return lambda: requests.get(url, timeout=10).json()


def native_prompt():
    native = ctypes.CDLL(None)
    function = native.POCIOSPromptLogin
    function.argtypes = [ctypes.c_char_p, ctypes.c_char_p, ctypes.c_char_p]
    function.restype = ctypes.c_char_p
    open_url = native.POCIOSOpenURL
    open_url.argtypes = [ctypes.c_char_p]
    open_url.restype = None

    def prompt(message, username):
        answer = function(TITLE.encode(), message.encode(), username.encode())
        if answer is None:
            raise RuntimeError("No window to show the sign in prompt")
        return json.loads(answer.decode("utf-8"))

    return prompt, lambda url: open_url(url.encode())


def website_post(requests, url, version):
    def post(username, password):
        response = requests.post(url, json={"username": username, "password": password,
                                            "version": version, "platform": "ios"}, timeout=20)
        return response.json()

    return post


def remembered_username(path):
    try:
        with open(path) as stream:
            return json.load(stream).get("username", "")
    except (OSError, ValueError, AttributeError):
        return ""


def remember_username(path, username):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w") as stream:
        json.dump({"username": username}, stream)
