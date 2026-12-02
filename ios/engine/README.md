# Experimental Panda3D iOS engine builds

This builds the **arm64 iOS Simulator** engine and a small independent render
probe. An optional **arm64 iPhoneOS compile-only** target is described below.
It does not change or launch the game. Neither target is an App Store package
or a supported port.

## Pinned inputs and requirements

* Apple Silicon Mac, Xcode with an iOS Simulator SDK and runtime. The observed
  run used Xcode 27.2 and iOS 27.2. Set `DEVELOPER_DIR` to the desired Xcode;
  neither script changes the global Xcode selection.
* Git, CMake 4.5.1, Ninja 1.13.2, and the Xcode command-line tools. Other
  versions have not been verified.
* Panda3D's unmerged `ios` branch at
  [`c2a5ace45b6c11f04b25ba25371f9b07fb7f17f5`](https://github.com/panda3d/panda3d/tree/c2a5ace45b6c11f04b25ba25371f9b07fb7f17f5).
  The build fetches this exact commit. `PANDA3D_SOURCE` can instead point to a
  trusted local mirror containing that commit; it does not change the pin.
* The official [CPython 3.15.2 iOS XCframework archive](https://www.python.org/ftp/python/3.15.2/python-3.15.2-iOS-XCframework.tar.gz).
  Its published SHA-256 is
  `0f9fc7f61ceb8278a69fc7ec6089aad81789a96fa42f31cfe6d2f5f860d20a62`;
  verify the archive before extraction. It contains both `Python.xcframework`
  and the `testbed` template. The build checks the headers and simulator
  architecture, but does not authenticate an already-extracted framework.
  See the [release page](https://www.python.org/downloads/release/python-3152/)
  for the published checksum and Sigstore attestation.

`patches/panda3d-ios.patch` contains the simulator build fixes, selected Python
C-API adaptations and the main-thread EAGL guards. The bit-array and
StopIteration adaptations draw on Panda3D master at
[`ec9ea0a93a7de249efea3f41b4fdf878f5e1650b`](https://github.com/panda3d/panda3d/tree/ec9ea0a93a7de249efea3f41b4fdf878f5e1650b);
other changes are local compatibility work. The patch also retains stack
protection and links the simulator extensions directly to the Python framework.
`patches/panda3d-ios-bgra.patch` uses Panda's existing RGBA conversion fallback
on GLES contexts exposing only Apple's BGRA texture extension. The legacy
BGRA internal format is invalid there; the fix was verified with the actual
game's check/X buttons and panel borders in the simulator.
`patches/panda3d-pointer-events.patch` fixes two independently reproduced
`InputDevice` bugs: reusing a pointer ID must replace its primary/secondary
metadata, and releasing a pointer must preserve phase `ended` after setting
pressure to zero. The shared build driver always applies it for both simulator
and device; no separate game-side pointer patch is needed for these builds.
`patches/panda3d-pointer-data-compat.patch` restores the desktop Python API
of `GraphicsWindow.getPointer()`: the iOS branch no longer published
`PointerData.getX()`, `getY()` or `getInWindow()`, so the game's existing
callers (for example Make-a-Pirate's drag-to-rotate on every `mouse1`) raised
`AttributeError` and stopped the frame loop on the first tap. `getInWindow()`
is true from a pointer's latest update until it is removed; for a touch, while
the finger is down.
`patches/panda3d-eagl-cancellation.patch` routes normal endings and cancellations
through the same guarded release path. It clears the matching primary touch,
removes the touch-ID association and recycles the ID only after queuing release.
Duplicate/untracked callbacks and touches exceeding the existing five-ID pool
are ignored rather than manufacturing pointer zero or recycling an invalid ID.
`patches/panda3d-eagl-multitouch.patch` builds on that release fix and queues
all tracked fingers into Panda's native event queue, bypassing the pinned
`MouseAndKeyboard` primary-pointer filter. The regular EventManager forwards
these events to messenger; no Python UI patch is required to produce them:

```text
poc-touch-begin(pointer_id, x_pixels, y_pixels)
poc-touch-move(pointer_id, x_pixels, y_pixels)
poc-touch-end(pointer_id, x_pixels, y_pixels)
poc-touch-cancel(pointer_id, x_pixels, y_pixels)
```

`pointer_id` is an integer stable from begin through end/cancel; coordinates
are doubles (Python floats), in framebuffer pixels measured from the top-left,
with positive x rightwards and y downwards. Coordinates use
`locationInView * layer.contentsScale`, including the final release/cancel
location. IDs are window-local, drawn from the existing five-ID pool, and may
be reused after release. Callback order is preserved in the FIFO event queue;
UIKit's unordered set does not define ordering among fingers in one callback.
Delivery to messenger occurs when the application's normal EventManager drains
that queue, not synchronously inside UIKit.

Cancellation has its own messenger event, while legacy InputDevice release
remains phase `ended` so primary mouse/DirectGUI taps retain their existing
behavior. Secondary fingers never become mouse buttons. Duplicate begins and
unknown move/end/cancel callbacks are ignored, as are excess fingers when the
pool is full. Active touch ownership is per-window, not a global association
on UIKit objects; window close/destruction cancels and releases outstanding
touches. `UIApplicationWillResignActiveNotification` (Control Center,
notification banners, calls, app switching) also cancels every tracked touch
with `poc-touch-cancel`, even where UIKit would not; later callbacks for those
fingers are ignored. While the app is inactive the game's UIKit pump does not
run Panda frames, so the queued cancels reach messenger on the next frame.

The primary touch (the first finger when no primary is active) always owns
pointer ID 0 when the pool allows. The pinned `GraphicsWindowInputDevice`
reports the lowest pointer ID as the emulated mouse position, so this keeps
the `MouseAndKeyboard` mouse1 press, the `MouseWatcher` hit position and
DirectGUI `suppressMouse` regions on the same finger. Only that finger
generates mouse1 down/up; after it lifts, the mouse position remains at its
last location until another new finger becomes primary. Secondary fingers
are delivered only through `poc-touch-*` and never press DirectGUI regions.
Mouse1 up is never suppressed by MouseWatcher (stock behavior), so a
cancelled primary (UIKit cancel, resign-active, window close/destruction)
first moves pointer 0 one window size beyond the top-left with an ordinary
`moved` update, then releases it. MouseWatcher therefore delivers the balanced
mouse1-up as *outside* the held region: a held PGButton/DirectButton returns to
ready without clicking and no region keeps hover. `MouseWatcherNode.hasMouse()`
stays true with that out-of-window position until the next primary touch,
like a desktop mouse dragged off the window. The existing out-of-window path
was not usable: pointers are never erased, so `get_pointer_in_window()` stays
true, and MouseWatcher processes buttons before `set_no_mouse()` in a frame
anyway. `poc-touch-cancel` still carries the real final touch location.
Secondary fingers are untouched. This does not implement a Python touch UI.
`ios/game/prepare.py` rejects engines whose `eaglGraphicsWindow.mm` lacks the
`"poc-touch-begin"`, `"poc-touch-cancel"` and
`UIApplicationWillResignActiveNotification` markers; rebuild after updating.
`patches/panda3d-direct-auto-interests.patch` restores Python 3 integer division
when decoding the Direct `AutoInterest` field's byte length. It matches the
verified Panda3D 1.10.16 implementation; without it, this pin passes a float to
`range()` and fails during distributed-object generation. Both target builds
always apply this Python-only fix before packaging Direct.
Panda3D's BSD license is in `PANDA3D-LICENSE`; the testbed patch is based on
CPython, whose license is in `CPYTHON-LICENSE`. Redistributors must preserve
the applicable notices, including for binaries.

On 2026-12-02 a clean build from this pin and patch completed with the
versions above. Both simulator XCTest probes passed; a screenshot captured
after the render marker showed the green card on the red background, and no
previously observed UIKit layer-thread assertion appeared in the logs. The
build used a local mirror of the pinned commit and the verified archive above.

## Build

Choose a new private workspace outside this repository. For example, after
downloading the archive into it:

```sh
export DEVELOPER_DIR=/Applications/Xcode.app/Contents/Developer
cd "$YOUR_IOS_WORKSPACE"
echo '0f9fc7f61ceb8278a69fc7ec6089aad81789a96fa42f31cfe6d2f5f860d20a62  python-3.15.2-iOS-XCframework.tar.gz' | shasum -a 256 -c
tar -xzf python-3.15.2-iOS-XCframework.tar.gz
cd "$YOUR_GAME_CHECKOUT"
ios/engine/build-simulator.sh "$YOUR_IOS_WORKSPACE/engine" "$YOUR_IOS_WORKSPACE/Python.xcframework"
```

The final `engine` path must not already exist. The script creates an isolated
source checkout, builds native host `interrogate` generators, applies the
patch and cross-compiles the extensions, Direct package, GLES renderer and
OpenAL plugin. `JOBS` controls parallelism (default 4). Results are in
`engine/simulator`; no generated binaries belong in this repository. The build
links against the supplied simulator framework and uses loader-relative rpaths;
moving or deleting the input framework invalidates the build configuration.
The build records a SHA-256 fingerprint of the simulator Python binary.
If a build fails after creating the new workspace, inspect its output and
remove that workspace yourself before retrying; the script never deletes it.

## iPhoneOS device compilation (no runtime verification)

The same pinned source and patches compiled successfully for **arm64 IOS**
(not IOSSIMULATOR), using the official XCframework's `ios-arm64` Python slice
and Xcode 27.2. This was an engine/library build, not a signed application.
No signing identity, provisioning profile or connected device was used.

Use separate dependency and engine workspaces; simulator archives cannot be
linked into the device build:

```sh
PANDA_IOS_TARGET=device ios/engine/build-deps.sh "$YOUR_IOS_WORKSPACE/device-deps"
PANDA_IOS_TARGET=device ios/engine/build-audio.sh "$YOUR_IOS_WORKSPACE/device-audio"
PANDA_IOS_DEPS="$YOUR_IOS_WORKSPACE/device-deps" \
PANDA_IOS_AUDIO="$YOUR_IOS_WORKSPACE/device-audio" \
  ios/engine/build-device.sh "$YOUR_IOS_WORKSPACE/device-engine" "$YOUR_IOS_WORKSPACE/Python.xcframework"
```

Both optional dependency sets were enabled in the observed device build:
OpenSSL, JPEG, PNG, FreeType and the MP3-only FFmpeg plugin. Their pins, license
obligations and TLS trust-store limitations are unchanged. Omitting either
dependency environment variable disables that optional set. The shared build
driver and dependency scripts default to the simulator; `build-device.sh`
selects the device target explicitly. Outputs are under `device-engine/device`.
The Python binary fingerprint records the selected **device** framework.

The five Python extension modules and eleven engine/plugin dylibs were checked
as arm64 Mach-O binaries with `LC_BUILD_VERSION` platform `IOS` and minimum
OS 15.0. Python imports bind to `@rpath/Python.framework/Python`, not flat
dynamic lookup, and engine rpaths are loader-relative. For example:

```sh
xcrun vtool -arch arm64 -show-build "$YOUR_IOS_WORKSPACE/device-engine/device/panda3d/core.so"
otool -L "$YOUR_IOS_WORKSPACE/device-engine/device/panda3d/core.so"
nm -m -u "$YOUR_IOS_WORKSPACE/device-engine/device/panda3d/core.so" | grep 'from Python'
```

This proves compilation and Mach-O linking only. Device Python import,
rendering, audio, TLS, touch, app lifecycle, framework packaging and signing
have **not** been run or verified. The simulator smoke scripts cannot execute
these device binaries. No device/App Store readiness is implied.

## Optional TLS, image and font dependencies

The default build has no OpenSSL. For the experimental simulator-only build
with HTTPS, JPEG, PNG and FreeType support, first build the pinned static
dependencies, then pass the resulting directory when building the engine:

```sh
ios/engine/build-deps.sh "$YOUR_IOS_WORKSPACE/deps"
PANDA_IOS_DEPS="$YOUR_IOS_WORKSPACE/deps" \
  ios/engine/build-simulator.sh "$YOUR_IOS_WORKSPACE/engine-with-deps" "$YOUR_IOS_WORKSPACE/Python.xcframework"
```

The dependency directory must be new. This fetches OpenSSL 3.5.9
(`45e844fa2a14ec92d146bd8f5778ac130b6625fb`), libpng 1.6.58
(`3061454d980de7d53608f594194cfac722721d2a`), libjpeg-turbo 3.2.0
(`c85e6b905bf237038faa936dab160ebfc5da0344`), and FreeType 2.15.0
(`37515cf56ba3349656049edbed89ffc6f6466f2d`). `PANDA_IOS_DEP_MIRROR_DIR`
can point to a trusted directory containing Git mirrors named `openssl`,
`png`, `jpeg` and `freetype`; revisions remain pinned. Dependencies and their
license notices are kept in the dependency workspace, not this repository.
Redistributors must comply with those licenses, including the IJG and FreeType
attribution requirements. This software is based in part on the work of the
Independent JPEG Group. The optional build uses the
[FreeType Project](https://freetype.org/).

The strict TLS patch refuses the game's `verify-ssl 0` and attempts to disable
verification. It requires certificate-chain and SAN hostname verification,
TLS 1.2 or newer, and ignores preapproved-certificate/name exceptions. It does
**not** use the operating system trust store or Panda's obsolete bundled roots:
the application must supply and maintain an appropriate PEM CA bundle using
`ca-bundle-filename`, `ssl-certificates`, or `HTTPClient.loadCertificates`.
Without a trusted CA, HTTPS fails closed. This is not a production trust-store
or certificate-update solution, and does not make the game's other network
protocols secure.
Plain HTTP and protocol redirects are not forbidden by this patch.

An independent iOS Simulator probe with this configuration loaded real game
JPEG/RGB textures and a BAM font, a PNG, and a FreeType TTF glyph. Against
loopback test servers it retrieved an HTTPS response with a trusted CA while
rejecting a wrong hostname and an untrusted certificate, despite attempts to
disable verification. Those private assets and short-lived test certificates
are not included. The render smoke tests below do not exercise TLS or codecs.
`smoke/tls_assets.py` contains the separate probe, but is not wired into
`run-smoke.sh`. To run it in a simulator Python test host, install it as
`panda_ios_render_smoke/__main__.py` and place an `assets` directory beside
it. Supply `ca.pem`, `untrusted.pem`, and `ports.json` containing the trusted
and untrusted loopback TLS server ports, in that order. The trusted server
must use a CA-signed certificate with `CN=localhost` and DNS SAN `localhost`
and return `PANDA_TLS_TEST_OK`; the untrusted server must use the unrelated
self-signed certificate in `untrusted.pem`. Also supply the four listed
`phase_2` files, a PNG as `test.png`, and a TrueType font as `test.ttf`.
Generate test certificates and private keys locally; never commit them.
For example, in a new private workspace outside the checkout:

```sh
mkdir -m 700 "$YOUR_IOS_WORKSPACE/tls-fixture"
cd "$YOUR_IOS_WORKSPACE/tls-fixture"
umask 077
openssl req -x509 -newkey rsa:2048 -nodes -days 1 -subj '/CN=Panda test CA' \
  -addext 'basicConstraints=critical,CA:TRUE' -addext 'keyUsage=critical,keyCertSign,cRLSign' \
  -addext 'subjectKeyIdentifier=hash' \
  -keyout ca.key -out ca.pem
openssl req -new -newkey rsa:2048 -nodes -subj '/CN=localhost' \
  -keyout server.key -out server.csr
printf 'subjectAltName=DNS:localhost\nbasicConstraints=critical,CA:FALSE\nkeyUsage=critical,digitalSignature,keyEncipherment\nextendedKeyUsage=serverAuth\nsubjectKeyIdentifier=hash\nauthorityKeyIdentifier=keyid,issuer\n' > server.ext
openssl x509 -req -in server.csr -CA ca.pem -CAkey ca.key -CAcreateserial \
  -days 1 -extfile server.ext -out server.pem
openssl req -x509 -newkey rsa:2048 -nodes -days 1 -subj '/CN=localhost' \
  -addext 'subjectAltName=DNS:localhost' -keyout untrusted.key -out untrusted.pem
python3 "$YOUR_GAME_CHECKOUT/ios/engine/smoke/tls_server.py" ports.json
```

Keep the loopback server running while testing; copy only `ca.pem`,
`untrusted.pem`, and `ports.json` into the app's probe assets. Stop it and
delete the test private keys afterwards. These test roots are not production
trust anchors.

## Optional MP3 audio decoder

The local game asset inventory contains MP3 and WAV audio. Panda's built-in
WAV decoder is already available; MP3 requires an additional decoder:

```sh
ios/engine/build-audio.sh "$YOUR_IOS_WORKSPACE/audio-deps"
PANDA_IOS_AUDIO="$YOUR_IOS_WORKSPACE/audio-deps" \
PANDA_IOS_DEPS="$YOUR_IOS_WORKSPACE/deps" \
  ios/engine/build-simulator.sh "$YOUR_IOS_WORKSPACE/engine-with-audio" "$YOUR_IOS_WORKSPACE/Python.xcframework"
```

`build-audio.sh` pins FFmpeg 6.1.4 at
`34277e12e80031c7f89494ba543684bc1dd0be8f` and builds only static libraries
with the MP3 demuxer/parser/decoder and audio resampler. Programs, networking,
external dependency autodetection, video decoders, GPL and nonfree components
are not enabled. `PANDA_IOS_FFMPEG_SOURCE` may point to a trusted local Git
mirror; the revision remains fixed. This is a compatibility pin, not a promise
of current security maintenance. `patches/panda3d-ffmpeg6.patch` adapts the
legacy engine to FFmpeg's const decoder descriptors.

The resulting `libp3ffmpeg` plugin statically incorporates LGPL-2.1-or-later
code. Preserve the supplied license/source notices and satisfy the LGPL's
source, modification and relinking obligations before distributing binaries;
this build is not distribution or App Store clearance.

Package **both** `libp3openal_audio.dylib` and
`libp3openal_audio.1.11.dylib`, and both `libp3ffmpeg.dylib` and
`libp3ffmpeg.1.11.dylib`, alongside the other engine libraries. The unversioned
names are needed for plugin discovery; omitting the OpenAL one caused an
observed fallback to `NullAudioManager`. Configure:

```text
audio-library-name p3openal_audio
load-audio-type mp3 p3ffmpeg
```

An independent simulator test decoded nonzero PCM from representative game
MP3 and WAV files, including all observed WAV encoding combinations (mono or
stereo, 8/16-bit PCM, 22.05/44.1/48 kHz). Both sample and streaming OpenAL
playback of the primary WAV/MP3 pair reached their expected ends, and the
simulator's CoreAudio RemoteIO output device started without an error.
This verifies decoding and backend playback, **not audible speaker output**.
An attempted test-only render tap captured no frames, and host screen/audio
capture was not authorized; no capture permission was requested. Actual audibility, mixing
quality, interruptions, backgrounding and physical-device audio remain
unverified.

`smoke/audio.py` is the independent backend probe (not a `run-smoke.sh`
mode). Install it as `panda_ios_render_smoke/__main__.py` in a simulator
Python test host; place representative, non-silent files of at most 30 seconds
at `audio/test.wav` and `audio/test.mp3` beside it. It checks nonzero decoded
PCM and both sample and streaming playback. The files are private inputs and
must not be committed. Additional WAV files in `audio/` are decoded as format
controls. A completion marker is backend evidence only, not a speaker recording.

## Simulator smoke tests

Create a dedicated simulator for the installed runtime, for example:

```sh
SIM=$(xcrun simctl create 'Panda3D smoke' com.apple.CoreSimulator.SimDeviceType.iPhone-17 com.apple.CoreSimulator.SimRuntime.iOS-27-2)
ios/engine/run-smoke.sh "$YOUR_IOS_WORKSPACE/engine" "$YOUR_IOS_WORKSPACE/Python.xcframework" "$YOUR_IOS_WORKSPACE/testbed" "$SIM"
PANDA_IOS_SMOKE_MODE=offmain ios/engine/run-smoke.sh "$YOUR_IOS_WORKSPACE/engine" "$YOUR_IOS_WORKSPACE/Python.xcframework" "$YOUR_IOS_WORKSPACE/testbed" "$SIM"
xcrun simctl delete "$SIM"
```

Each invocation refuses to overwrite an existing `engine/smoke-main` or
`engine/smoke-offmain` directory. They contain the generated testbed, Xcode
results, build log and test log. The testbed's simulator Python binary must
match the fingerprint recorded during the engine build. If testbed setup or
testing fails, remove the generated smoke directory yourself before retrying.
The main probe checks the thread, imports
Direct and native modules, opens a window and renders a green card on red for
400 frames while pumping the main run loop. It checks for the previously
observed UIKit diagnostic; it does not automatically inspect pixels. To
capture pixels, run the main test in the background and, **after** the real
`PANDA_IOS_RENDER_READY` line appears in its `test.log`, run
`xcrun simctl io "$SIM" screenshot "$YOUR_IOS_WORKSPACE/render.png"`.
The off-main test verifies that opening a window from a worker is rejected.
The testbed uses ad-hoc signing solely for the simulator; no device signing
identity is required. Only delete the simulator you created.

### Synthetic pointer regression (no UI or game)

The independent native probe checks secondary→primary→secondary reuse of one
finger ID and the queued primary finger begin/end sequence, including final
zero pressure and phase `ended`. It exercises the real engine `InputDevice`,
not a Python replacement, and follows EAGL's release call sequence. It does
not send UIKit touches or prove that a physical/simulated tap activates a game
button.

Use the engine workspace and exact Python XCframework used to build it:

```sh
SIM=$(xcrun simctl create 'Panda3D pointer' com.apple.CoreSimulator.SimDeviceType.iPhone-17 com.apple.CoreSimulator.SimRuntime.iOS-27-2)
xcrun simctl boot "$SIM"
xcrun simctl bootstatus "$SIM" -b
python3 ios/engine/run-pointer-smoke.py \
  "$YOUR_IOS_WORKSPACE/engine" "$YOUR_IOS_WORKSPACE/Python.xcframework" \
  "$SIM" "$YOUR_IOS_WORKSPACE/pointer-probe"
xcrun simctl shutdown "$SIM"
xcrun simctl delete "$SIM"
```

The final probe directory must be new and outside this checkout. It contains
the compiled executable, exact compiler invocation and `probe.log`. The runner
checks the engine's Python fingerprint and arm64 simulator platform before
compilation. No testbed app, server, window, device signing or game process is
required. A regression exits nonzero; expected successful markers include:

```text
PANDA_IOS_POINTER_REUSE initial_primary=0 reused_as_primary=1 reused_as_secondary=0
PANDA_IOS_POINTER_EVENTS begin_end_ok=1
```

On 2026-12-02 this pointer probe passed against a fresh simulator engine built
through the shared recipe, before the cancellation follow-up below. A separate
clean device engine build also completed,
including all five Python extensions, GLES, OpenAL and MP3, with TLS/image/font
dependencies enabled on both targets. Mach-O audits checked all 16 binaries per
target as arm64 `IOSSIMULATOR`/`IOS`, minimum iOS 15, with loader-relative rpaths;
device outputs were unsigned. Device validation remains compilation only,
not execution.

Without the pointer patch, the pinned engine retained `reused_as_primary=0`
and emitted release phase `began` (0), not `ended` (2).

### Synthetic EAGL multitouch and cancellation regression

Use the same runner with `--eagl`, a new output directory and a dedicated
booted simulator:

```sh
python3 ios/engine/run-pointer-smoke.py --eagl \
  "$YOUR_IOS_WORKSPACE/engine" "$YOUR_IOS_WORKSPACE/Python.xcframework" \
  "$SIM" "$YOUR_IOS_WORKSPACE/eagl-cancel-probe"
```

Probe output must be outside the checkout or inside the selected generated
engine workspace, and must not already exist.

This mode links the engine's actual EAGL/GLES object files into a headless
native executable because the EAGL C++ classes are hidden inside the plugin.
It calls the real handlers using ordinary `NSObject` stand-ins, **not real or
injected UIKit touches**. It also runs the real `MouseAndKeyboard` conversion
to verify an emulated mouse1 down is paired with exactly one up.

The cases cover a nonzero primary touch ID, cancellation while a secondary
remains active, secondary-only cancellation, acquisition of a new primary,
normal ending, repeated/late callbacks, duplicate begins, ID reuse and pool
exhaustion. The multitouch extension checks exact event names, integer/double
parameter types, fractional scaled coordinates (including distinct final
locations), FIFO interleaving of two fingers before one data-graph frame,
secondary-finger delivery without additional mouse buttons, window-local
ownership, close/destructor cancellation, release of retained touch objects,
primary-touch ownership of the emulated mouse pointer (including handoff to a
new primary while a secondary is held) and resign-active cancellation with
late-callback rejection and observer removal on destruction. A real
`MouseAndKeyboard` -> `MouseWatcher` -> `PGButton` data graph checks that a
normal tap clicks, while a UIKit-cancelled (with a secondary still held) or
resign-active-cancelled press does not click, clears hover and leaves the
secondary pointer intact, and a later tap clicks again
(`PANDA_IOS_EAGL_PGBUTTON_CANCEL`). Success ends with `PANDA_IOS_EAGL_SYNTHETIC_MULTITOUCH_OK 1` (and the original
cancellation success marker).

The legacy InputDevice intentionally reports cancellation as phase `ended`: the pinned
mouse, watcher and gesture consumers do not consistently handle phase
`cancelled`. It does not automatically promote an already-active secondary
touch; the next new touch can become primary, matching normal release behavior.
This is release normalization, not a complete gesture-cancellation policy;
application handlers for raw `mouse1-up` still receive the release.
The separate `poc-touch-cancel` event preserves cancellation for new consumers.
Actual UIKit dispatch, real multi-touch, game-button behavior and device touch
execution remain unverified.

On 2026-12-02 fresh pinned source checkouts accepted the complete cancellation
patch stack for both SDKs. All six EAGL Objective-C++ objects were recompiled and
the GLES plugin relinked for simulator and device, reusing the unchanged verified
core/dependencies. The control failed before this fix; the new EAGL probe and
the existing pointer probe passed afterwards. This was targeted EAGL
compilation/linking, not another full clean engine build or device execution.

A subsequent run of both authoritative build scripts completed full clean
simulator **and** device builds with the complete cancellation patch stack.
Only the verified dependency workspaces were reused, not engine objects or
CMake caches. Both pointer and EAGL cancellation probes then passed against
the fresh simulator outputs. The new build/source origins were checked.
This still does not establish real UIKit touch dispatch or physical-device
execution.

## Direct auto-interest regression

Run this focused **host** check with a Python environment containing Panda3D
(observed: host Panda3D 1.10.16). Select the actual module from a newly built
engine, rather than silently testing the host's already-correct Direct module:

```sh
python3 ios/engine/run-direct-smoke.py \
  "$YOUR_IOS_WORKSPACE/engine/simulator/direct/distributed/DistributedObject.py"
```

For a device build, select
`device-engine/device/direct/distributed/DistributedObject.py` instead.
The test executes that file's real `getAutoInterests()` method using the host's
native `DCPacker` and synthetic DC field bytes. It covers an empty field, single
zones including both uint32 boundaries, and preservation of the existing
multiple-auto-interest rejection. The unpatched pin fails with a float
`TypeError`; the one-line upstream-compatible fix removes it.
This is not device or simulator execution. Existing engine workspaces are not
modified by updating these recipes; rebuild in a new workspace to include it.

After the native builds described above, this Python-only fix was verified
separately in fresh pinned source checkouts with the full patch stack for both
targets. Panda's actual `CopyPython.cmake` packaging step produced Direct files
that passed the host regression; their entire `getAutoInterests()` method also
matched upstream Panda3D 1.10.16's AST. The old source failed the same regression.
No native recompilation was needed or performed for this check, and the earlier
immutable engine outputs still predate this Direct fix.

A subsequent run of both authoritative build scripts completed full clean
simulator and device engine builds **including this Direct patch**, reusing only
the verified static dependencies. Both built Direct packages passed the host
regression. Fresh source/host/target origins, Python linkage, optional features,
arm64 platforms and unsigned device outputs were audited. These new builds
include the fix; older workspaces are not retroactively updated. This does not
add simulator gameplay or physical-device execution evidence.

## Limits

The EAGL backend requires window creation and layer-backed rendering on the
UIKit main thread with Panda's threaded rendering disabled; it rejects rather
than supports off-main rendering. The run-loop pumping here is a smoke-test
technique, not a finished application lifecycle. Framebuffer, shader, texture
extension and window-property warnings remain. OpenGL ES is deprecated;
OpenAL playback, touch, comprehensive game assets, production networking,
media, performance, physical devices and distribution have not been validated.
The optional codec, font and loopback TLS checks above do not establish game
network play. FFmpeg is absent unless the optional audio build is selected;
that build does not provide general video decoding. The engine reports 1.11.0
while the game specifies Panda3D 1.10.x. A successful smoke test does not imply
the game works.
