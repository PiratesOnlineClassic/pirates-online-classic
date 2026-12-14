# Panda3D Android patch audit

Android wheel source pin: `418d041252ab55850258012399bc63938552f65b`
(2025-11-04), as identified from the published Android wheel notes. The host
deployment tools use a separate pinned Panda3D development wheel. Audit of
current upstream master (`ec9ea0a93a7de249efea3f41b4fdf878f5e1650b`, checked
2026-12-14) was also used to identify already-fixed iOS patch content. The
local patch applies cleanly to the Android wheel source pin, but has not yet
been rebuilt into the smoke APK.

| Existing iOS patch | Android decision |
| --- | --- |
| `cpython-offmain.patch` | XCTest dispatches interpreter work off UIKit's main queue. Android has no XCTest/UIKit path; discard. |
| `cpython-testbed.patch` | Changes the iOS XCTest harness. Android uses Panda's native PythonActivity and bundle runtime; discard. |
| `libjpeg-simulator.patch` | Adds an iOS simulator CMake architecture workaround. Android uses NDK toolchain architecture detection; discard. |
| `panda3d-direct-auto-interests.patch` | Platform-neutral Python 3 division fix. Current Panda source already uses `//` at `DistributedObject.py:126`; no local carry. |
| `panda3d-direct-selection.patch` | Platform-neutral editor global lookup. Current Panda source already uses `base.direct`; no local carry. |
| `panda3d-eagl-cancellation.patch` | UIKit touch-ID reuse and window cleanup. Do not port Objective-C; equivalent Android lifecycle cancellation is in the local C++ patch. |
| `panda3d-eagl-multitouch.patch` | EAGL/UIGesture event production. Android uses NDK MotionEvent IDs and the same messenger event names; equivalent Android implementation is in the local C++ patch. |
| `panda3d-ffmpeg6.patch` | const-correct FFmpeg API update. Current Panda source already uses const `AVCodec *`; no local carry. Android wheel also contains `p3ffmpeg`, but game audio format support still needs runtime checks. |
| `panda3d-gles2-default-shader.patch` | iOS GLES2 fixed-function state workaround. Current engine uses the shaderpipeline branch; do not carry unless an Android model smoke test demonstrates the same defect. |
| `panda3d-ios-bgra.patch` | Works around Apple's APPLE BGRA texture rule. Android's EXT extension has different requirements; discard and validate Android texture formats directly. |
| `panda3d-ios-strict-tls.patch` | Prevents iOS from proceeding with a missing SSL context. Android wheel includes CPython `_ssl` and OpenSSL. Configure verified TLS and a CA bundle, then add an Android-specific guard only if a test reproduces a null context. |
| `panda3d-ios.patch` | Bundles iOS compiler flags, CPython compatibility, and EAGL changes. Android's upstream `PythonActivity`, NDK window, GLES2 and CPython 3.13 build path replaces this stack; no wholesale carry. |
| `panda3d-pointer-data-compat.patch` | Current upstream publishes `PointerData.get_x/get_y/get_in_window`; this was an iOS branch regression, not an Android gap. |
| `panda3d-pointer-events.patch` | Fixes iOS branch pointer-map metadata and `PointerPhase` ending. Current Android master uses a different pointer API; multitouch is delivered as messenger events, preserving stock Android's mouse emulation. |

## Local Android patch

`patches/panda3d-android-multitouch.patch` changes only
`AndroidGraphicsWindow`. It reports touch/stylus pointers from `MotionEvent`
as `poc-touch-begin/move/end/cancel`, tracks platform pointer IDs until release,
subtracts the NDK content rectangle from coordinates, preserves callback and
pointer ordering in Panda's event queue, cancels all tracked touches on focus
loss/surface teardown, releases synthetic primary mouse1 outside the window,
publishes app pause/resume messages, and exports Android's private
`internalDataPath` through `POC_ANDROID_FILES_DIR`. Hardware mouse events remain
on Panda's stock mouse path.

The patch passes `git apply --check` against the pinned Android wheel source.
It is not yet compiled or runtime-tested; the smoke APK proves only the
unmodified upstream Android wheel. Android WindowInsets delivery, app message
consumers, native text input, audio focus, and server reconnection still need
implementation and validation.

## Phase 2: local patch contents (applied to Panda3D master `ec9ea0a9`)

The patch is now compiled into locally built wheels (`build-engine.sh`)
and runtime-verified on the emulator. It contains:

- `androidGraphicsWindow.{cxx,h}`: stable-ID multitouch
  (`poc-touch-begin/move/end/cancel` with framebuffer coordinates),
  primary-finger mouse1 emulation tracked by pointer ID (never index 0,
  no promotion of secondaries), duplicate-begin degradation to move,
  idempotent cancellation on focus loss / surface teardown / destroy
  with the pointer moved outside *before* the synthetic release (normal
  lifts release at the finger position so PGButton clicks still fire),
  `poc-app-pause`/`poc-app-resume` events, and
  `POC_ANDROID_FILES_DIR` publication.
- `android/android_main.cxx` + `pandatool/src/deploy-stub/android_main.cxx`:
  publish `POC_ANDROID_FILES_DIR` (app-private files dir) before
  Python/game startup so writable config/log paths exist before any
  graphics window; do not `DetachCurrentThread` on exit (ART aborts
  with "attempting to detach while still running code" when the app
  quits from the JNI entry thread).
- `panda/src/downloader/bioPtr.cxx`: do not pass
  `AI_V4MAPPED|AI_ADDRCONFIG` to `getaddrinfo` on Android — bionic
  rejects them with EAI_BADFLAGS, which broke every outgoing game
  connection ("Failed to resolve 10.0.2.2: Invalid value for ai_flags").
- `panda/src/glstuff/glGraphicsStateGuardian_src.cxx`: on OpenGL ES,
  upload luminance and BGRA textures as RGBA (Panda's existing CPU
  conversion helpers expand them). ES2-core-only drivers reject
  `GL_LUMINANCE_ALPHA` internal formats and some drivers that advertise
  `GL_EXT_texture_format_BGRA8888` still reject `GL_BGRA` in texStorage;
  both made fonts/GUI/terrain textures render white or black.

Reaudited iOS patches against this source: `direct-auto-interests`,
`direct-selection`, and `pointer-data-compat` fixes are already
upstream; the EAGL multitouch/cancellation patches are reimplemented
for Android above; the remaining iOS patches are Apple-specific and
not carried. Two shared-game compatibility fixes landed with this
work: `MapDecor` tolerates missing decor models instead of aborting
world generation, and the Android boot installs no-op debug helpers
(`exceptionLogged`, `quickProfile`, …) that Panda's PythonUtil only
defines under `__debug__` but frozen (-O) builds lack.
