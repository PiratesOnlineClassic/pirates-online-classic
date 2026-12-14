# Android port architecture decisions

Status: initial decisions plus implementation evidence through the first
ARM64 renderer smoke build. The smoke artifact is not a playable build.

## Repository baseline

`feature/android` starts at `origin/ios` (`ef17d4ba`). The fork and upstream
`ios` refs are the same commit, and the fork and upstream `master` refs are the
same commit (`1e4e0c01`). The iOS branch contains the mobile GUI, touch, safe
area, storage, boot, keyboard, lifecycle, and engine experiments. It predates
current master gameplay fixes. Current upstream `master` was merged into
`feature/android` in commit `083eeb5c`; neither existing branch was changed.

## Runtime and packaging

Use Panda3D's maintained Android deployment path (`build_apps` /
`bdist_apps`) and its native Android `PythonActivity` as the starting point.
It embeds CPython, packages Panda's native libraries and Python files, and
produces a signed installable artifact through Android's bundle tooling. Keep
the entry point and Android Java/native adapter under `android/`; do not put
Android conditionals into the desktop launcher.

The published Android wheel/build ecosystem targets CPython 3.13 and
Panda3D 1.11 development builds. Use the latest security release of CPython
3.13 as the initial compatibility target: Panda's documented Android runtime
has not yet moved past 3.13. Exact wheel hashes, Android SDK, NDK, JDK, and
bundle tool are pinned in `android/dependencies.lock`. The repository's normal
desktop dependency (`panda3d>=1.10,<1.11`) remains unchanged. Build only
`arm64-v8a` for the first APK; retain an emulator-compatible x86_64 build only
if it can use the same pinned source and artifacts.

Select Panda's GLES2 renderer and OpenAL audio plugin. Package original game
resources only from a user-supplied/legal resource tree into an external build
workspace; never add those resources or signing material to git. Android
`filesDir` is the writable root for config, logs, caches, and runtime-generated
files. Bundled resources remain read-only. Apply immersive landscape mode and
use Android WindowInsets for safe-area values.

Panda's documented Android bundle route has no Google Play dependency. Use
`bundletool` to produce a universal or arm64 APK, signed with a locally
generated development key stored outside the repository. The source build and
APK must be reproducible from pinned public inputs and documented asset
preparation steps.

## Input and lifecycle

Retain the Python touch controls and tap-assist logic, generalizing their
platform predicate to a shared mobile capability only after tests cover both
iOS and Android. Panda Android currently receives native input in
`AndroidGraphicsWindow::handle_motion_event`, but the upstream implementation
only reports the primary pointer's coordinates. Add the multitouch contract at
that engine boundary (or upstream it if accepted), then forward events to
Panda's event queue. Native Android touch events must enter Panda's messenger as
`poc-touch-begin/move/end/cancel(pointer_id, x, y)`, with stable pointer IDs,
ordered delivery, framebuffer coordinates, and primary-pointer mouse behavior
matching the documented iOS contract. Leave combat, movement, and UI behavior
in shared Python.

Use Android lifecycle callbacks to stop/resume frame processing and audio,
cancel active touches on focus loss, preserve/recreate the render surface, and
notify the existing network client to reconnect after transport loss. Android
text entry should use the platform IME and feed the existing game chat/login
field events. Authentication remains the existing game login protocol; no
Google identity or Play Services dependency is introduced.

## Engine patch policy

Do not port the iOS engine patch stack wholesale. First build and render with
the upstream Android engine. Review each iOS patch against Android source and
tests; carry only a proven platform-neutral fix or replace Apple APIs with an
Android-native implementation. The iOS EAGL/UIKit patches are not Android
patches. The pointer contract belongs in the Android input adapter unless
upstream Panda can provide it without changing primary mouse semantics.

TLS certificate verification is a release blocker. The selected Android wheel
contains `_ssl` and OpenSSL libraries, but verified handshakes and Android CA
trust-store behavior have not been tested. Add trust-store loading if runtime
testing shows the system store is not available. Never ship disabled
verification or a permissive fallback.

## Validation gates

1. Reproducible blank GLES2 render, input, audio initialization, lifecycle,
   TLS, and private-storage smoke APK.
2. Load a legally supplied sample of actual game models, textures, fonts,
   animations, and audio.
3. Run shared mobile tests and Android adapter tests; prove multitouch ordering,
   IDs, coordinate conversion, cancellation, and mouse emulation.
4. Validate on emulator where practical, then on a Galaxy S24 Ultra before
   claiming physical compatibility.
5. Test against an isolated development server only. Production server access
   and real credentials are out of scope without separate explicit approval.

The first upstream `bdist_apps` runtime packaging and universal ARM64 APK
signing succeeded. The artifact is 54,933,180 bytes (52.4 MiB). One clean
run measured 3 seconds for `bdist_apps` and 5 seconds end-to-end; one
incremental run measured 4 seconds and 7 seconds respectively. Signature
verification passed. Manifest inspection confirmed landscape, min API 26,
target API 36, and `usesCleartextTraffic=false`. This is compilation and
packaging evidence only. The smoke APK was not installed because the T3 Device
panel agent failed to start; no emulator or physical-device behavior is
verified. The multitouch patch applies to the Android wheel source pin but is
not compiled or included. Gameplay, startup/load/frame timing, memory, and
installed size remain unmeasured.

## Upstream references checked 2026-12-14

- [Panda3D Android build guide](https://docs.panda3d.org/1.11/python/distribution/building-for-android)
- [Panda3D Android deployment discussion and current wheel notes](https://discourse.panda3d.org/t/deployment-for-android/28226)
- [Panda3D Android source build instructions](https://github.com/panda3d/panda3d#android)

## Phase 2 implementation (2026-12-14)

The game now boots natively on Android from a signed APK containing the
original Python client and expanded resources (see `android/README.md`):
first launch extracts bundled assets to the app-private files directory,
then runs the game's own `build/client_main.py`. Verified on the x86_64
SDK emulator (API 36): developer login, avatar chooser, character
creation, tutorial jail/island/cabin steps, sea-chest/journal UI, and
Port Royal spawn (skip-tutorial dev avatar) with touch movement, camera
look, USE/DRAW/JUMP, HUD and dialogs. The ARM64 APK is built from the
same patched engine source and verified by signature and binary
inspection (patched multitouch/TLS strings present); it has not been run
on a physical Galaxy S24 Ultra.

Engine changes live in one patch file
(`android/patches/panda3d-android-multitouch.patch`, against Panda3D
master `ec9ea0a9`) built by `android/build-engine.sh`: stable-ID
multitouch with correct cancel/no promotion semantics, private-storage
publication before Python startup, the bionic `getaddrinfo` flags fix
that otherwise breaks all outgoing connections, RGBA upload for
luminance/BGRA textures on ES drivers without those internal formats,
and the exit-teardown detach fix. Freeze-time gaps (DC-imported classes,
world-data modules, dynamic localizer/direct modules) are generated
into the staging manifest by `prepare_game.py`; `fixup_aab.py` renames
CPython extension libraries Android's loader cannot resolve.

Known limitations: some sRGB/compressed textures still render incorrectly
under the emulator's SwiftShader translator (white terrain, black
foliage); audio uses Panda's null manager on the `-no-audio` emulator
(the OpenAL plugin fails to load there); native IME soft-keyboard entry
is not wired (hardware-key events work, and chat is disabled inside the
tutorial); the right-edge HUD icons sit partially off-screen at some
aspect ratios; the mysterious-island decor models are absent from the
available resource set and are tolerated via dummy geometry. Physical
device verification, sailing/combat progression beyond Port Royal
arrival, background/resume, and network-reconnect behaviour remain to
be tested on hardware.
