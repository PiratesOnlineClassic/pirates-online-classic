# Android port build work

Phase 2 delivers a signed APK containing the actual game (original Python
client + expanded resources) that boots on Android, logs in to an isolated
development server, creates a pirate, and enters Port Royal. The renderer
smoke app (`build-smoke.sh`) remains as a minimal engine sanity check.

## Engine wheels (patched Panda3D)

`android/build-engine.sh` builds patched Panda3D Android wheels
(arm64-v8a for the physical-device deliverable, x86_64 for the emulator)
from Panda3D master at the commit pinned in `dependencies.lock`, applying
`android/patches/panda3d-android-multitouch.patch`. See
[engine-patches.md](engine-patches.md) for what the patch does and why.
The script also works around two upstream packaging bugs (x86_64 OpenSSL
objects shipped in every thirdparty ABI directory; AppleDouble files in
the thirdparty tarball). Outputs land in `~/.cache/poc-android-classic/wheels/`
(alongside the stock rdb.name wheels used by the smoke build).

## Game APK

```sh
export ANDROID_SDK_ROOT="$HOME/Android/Sdk"
export JAVA_HOME=/path/to/jdk-17
# stock upstream wheels (smoke-level engine, no multitouch patch):
android/build-game.sh --abi x86_64 --server 10.0.2.2
# patched wheels from build-engine.sh:
android/build-game.sh --abi arm64-v8a --server 192.168.4.68 \
    --panda-wheel ~/.cache/poc-android-classic/wheels/panda3d-1.11.0-cp313-cp313-android_arm64.whl
```

`build-game.sh` stages the game with `prepare_game.py` (original code
symlinked/copied into a staging tree outside the repo, expanded resources
copied in, dev-server host baked into `android_client.json`, tutorial
skipping enabled for dev builds), freezes it with Panda's `bdist_apps`,
renames CPython extension libraries whose ABI suffix Android's
`findLibrary` cannot resolve (`fixup_aab.py`), and produces a signed APK
in `dist/android/` via bundletool. Signing keys, wheels, staging trees and
resources stay outside git under `~/.cache/poc-android-classic`.

On first launch the boot entry (`android_game_boot.py`) extracts the
bundled resources/config/dclass files from the APK assets into the app's
private files directory (the asset VFS mount cannot list directories, so
extraction follows the packaged `extract-manifest.json`), installs the
bundled CA file for verified TLS, sets the VFS working directory to the
game folder (Panda's VFS cwd is captured at engine init), then runs the
game's own `build/client_main.py`. No gameplay logic lives in the boot.

## Development server

The APK talks plain TCP to Astron on port 6667 (the game's developer
account login; no website, no production server, no real credentials).
From an emulator, `10.0.2.2` reaches host loopback. For a physical
device, use the host's LAN IP (or `ios/game/forward-lan.py`).

```sh
# astrond binary (gitignored): build the pirates-og docker image and copy
# the binary out, or build Astron from source.
docker build -f /home/glare/dev/pirates-og/deploy/Dockerfile.astron \
    /home/glare/dev/pirates-og -t poc-astron
docker create --name poc-astron-x poc-astron
docker cp poc-astron-x:/usr/local/bin/astrond astron/astrond
docker rm poc-astron-x

# server python env (repo requirements pin panda3d 1.10.x server-side)
uv venv --python 3.11 /tmp/poc-venv
uv pip install --python /tmp/poc-venv/bin/python -r requirements.txt

# stage + run loopback-only cluster (Astron + UberDOG + AI)
export PATH=/tmp/poc-venv/bin:$PATH PYTHONPATH="$PWD"
ios/game/run-local-server.sh /tmp/poc-server-test /path/to/poc-resources
```

Login uses the fixed developer username baked into the APK
(`android-dev`); the developer account DB accepts it without a password.
To also skip the tutorial for new avatars on the server side, set
`skip-tutorial #t` in the staged `game/config/dev.prc` (and
`general.prc`) before starting the services; the client defaults match
via `prepare_game.py`.

## Emulator verification (Phase 2 evidence)

Standard SDK emulator workflow (no T3 Device panel dependency):

```sh
avdmanager create avd -n poc-android-api36-x86 \
  -k 'system-images;android-36;google_apis;x86_64' --abi x86_64 --device pixel_9
emulator -avd poc-android-api36-x86 -no-window -gpu swiftshader_indirect
adb install -r dist/android/pirates-online-classic-game-x86_64.apk
adb shell am start -n online.piratesclassic.androiddev/org.panda3d.android.PythonActivity
```

Verified on the x86_64 emulator (API 36, KVM): cold boot to login,
developer login, avatar chooser, character creation (all pages),
tutorial jail → island → cabin → sea-chest/journal steps, and Port Royal
spawn (skip-tutorial avatar) with touch movement, camera look, USE/DRAW/
JUMP buttons, NPC quest dialog, HUD and inventory/journal opening.
Screenshots were captured at each milestone during development.

Not verified: physical Galaxy S24 Ultra (no device available), arm64
APK execution (built and signature/strings-verified only), native IME
soft-keyboard text entry (hardware-key events via adb work; chat itself
is disabled inside the tutorial), audio output (emulator runs with
`-no-audio`; the OpenAL plugin currently fails to load there and falls
back to Panda's null audio manager), and texture fidelity for some
sRGB/compressed textures under the emulator's SwiftShader translator
(terrain/button art can render white/black; see engine-patches.md).
