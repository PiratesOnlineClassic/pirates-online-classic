# Experimental iOS Simulator game host

This is a **loopback-only development experiment**, not a production launcher
or supported port. It bundles the real game code and
expanded game resources; no offline HTTP or authentication shims are used.
The local developer-account protocol is **plaintext TCP**. Never connect this
build to a remote server or use real credentials. The account name is fixed
to `ios-simulator-smoke`.

The host runs CPython and Panda on the UIKit main thread and experimentally
pumps the UIKit run loop from Panda. Touch input, lifecycle, audible output, production
authentication, certificates and real network play are not established.
An isolated simulator retry crashed in `EAGLGraphicsWindow::open_window`;
startup is not yet reliable.
The host pauses Panda's frame loop while UIKit reports the application
inactive, continuing to pump UIKit until it becomes active again. This guard
has simulator-build and standalone simulator CPython unit coverage with mocked
activity states only; real interruptions, background suspension, reconnects
and resume are not verified.
The optional engine MP3 build is packaged automatically when enabled; without
it, MP3 music and effects are unavailable. Strict Panda HTTPS verification remains
enabled, but Panda requires an explicitly configured maintained CA bundle;
this host does not provide a production trust store. The local account server
does not exercise HTTPS.

## Prerequisites

* Apple Silicon Mac and Xcode; the simulator path also needs a booted iOS
  Simulator. Set `DEVELOPER_DIR`
  locally, without changing global Xcode settings. See `../engine/README.md`
  for the official CPython 3.15.2 XCframework archive, its SHA-256, license,
  engine prerequisites and build instructions. Extract the verified archive
  into a private workspace, retaining its `Python.xcframework` and `testbed`.
* Build the optional codec/TLS engine as described there: `build-deps.sh`,
  then `PANDA_IOS_DEPS=... build-simulator.sh`. The engine must contain the
  integrated APPLE BGRA, pointer event and Direct auto-interest fixes,
  JPEG/PNG/FreeType, GLES2/EAGL, and strict TLS.
  The staging script checks these options and the framework fingerprint. Do
  not use the default engine without those dependencies. For MP3 support,
  also build the optional audio dependencies with `build-audio.sh` and set
  `PANDA_IOS_AUDIO` when building the engine, as documented there. Staging
  copies both plugin names and selects the MP3 decoder when FFmpeg is enabled.
  Independent simulator tests verified nonzero decoded PCM and OpenAL backend
  playback, not audible output. The statically linked FFmpeg plugin carries
  LGPL source, notice and relinking obligations; see the engine README.
  Staging checks the packaged Direct auto-interest fix and rejects older engine
  builds rather than modifying the engine's Python code.
* Expanded, legally obtained game assets in a directory containing `phase_2`,
  `phase_3`, `phase_4` and `phase_5`, plus a host `astron/astrond` executable.
  Resources are not included here. Follow dependency license requirements
  before distributing any resulting app.
* Host Python with Panda3D, requests and semidbm installed for the local server.
  The simulator also needs separate genuine **pure Python** copies of
  requests, urllib3, idna, certifi, charset_normalizer and semidbm. For
  example, install these into a new private dependency directory using
  `python3 -m pip install --no-compile --no-binary=:all: --target "$WORK/python-deps" requests==2.32.3 semidbm==0.5.1`.
  Review and pin the transitive dependencies for your environment. The stager
  rejects native extensions, symlinks and a `requests.py` stub; it only
  copies these named packages and their metadata. No `pip` or downloads run
  inside the game build.

## Build and run

Choose a private directory outside the checkout; each output workspace must
be a new path. Define these variables for your system:

```sh
export DEVELOPER_DIR=/Applications/Xcode.app/Contents/Developer
export WORK=/absolute/path/to/private-workspace
export RESOURCES=/absolute/path/to/expanded-resources
export SIMULATOR=YOUR-BOOTED-SIMULATOR-UUID
```

The engine build applies the pointer event fixes automatically. Its standalone
synthetic regression is documented in `../engine/README.md`; it does not
verify physical touch, UIKit cancellation or gameplay input.

From the game checkout, in one terminal start the local developer cluster:

```sh
ios/game/run-local-server.sh "$WORK/server" "$RESOURCES"
```

Wait for `Loopback developer server ready`. The script stages its own
configuration and databases, binds Astron listeners to `127.0.0.1`, disables
RPC and Discord notifications, and does not copy `config/server.prc`.
It stops the three processes on Ctrl-C or termination. It needs ports TCP
6667 and 7199 and UDP 7197 free. The local account database persists only in
the new server workspace. Do not expose or forward these ports.

In another terminal:

```sh
ios/game/build-simulator.sh "$WORK/game" "$WORK/Python.xcframework" \
  "$WORK/testbed" "$WORK/engine-with-deps" "$RESOURCES" "$WORK/python-deps" "$SIMULATOR"
ios/game/run-simulator.sh "$WORK/game" "$SIMULATOR"
```

The build copies resources and source into the workspace and uses ad-hoc
simulator signing; it does not change global signing settings. Its log is
`$WORK/game/build.log`. The app uses bundle ID
`org.piratesonlineclassic.iosdev`; launching replaces a running instance of
that app on the selected simulator. Inspect recent output:

```sh
xcrun simctl spawn "$SIMULATOR" log show --last 5m --style compact --predicate 'process == "iOSTestbed"'
```

Expected markers include `IOS_GAME_REAL_HTTP` with a requests version and
`verify_ssl 2`, `IOS_GAME_UIKIT_MAIN_THREAD_OK`, and `IOS_GAME_STAGE` entries
for `performLogin`, `acceptLogin` and `enterWaitForAvatarList`. The visible
avatar chooser and dock demonstrate only developer login; they are not a
production security or gameplay certification. The experimental portrait
render still shows scene geometry artifacts; layout and rendering are not
finished. `xcrun simctl terminate
"$SIMULATOR" org.piratesonlineclassic.iosdev` stops the app. Stop the local
server separately. Inspect logs and clean up private workspaces yourself.

To run focused staging checks:

```sh
PYTHONDONTWRITEBYTECODE=1 python3 -m unittest discover -s ios/game -p 'test_*.py'
bash -n ios/game/*.sh
```

## Unsigned iPhoneOS compile-only app

This separate path builds and audits an **unsigned** arm64 iPhoneOS `.app`.
It does not sign, provision, install or run the app. It is not a distributable
IPA, a signing workaround, or evidence of physical-device readiness. The
bootstrap still targets `127.0.0.1`; a phone's loopback is the phone itself,
not the development server on the Mac. Device networking and authentication
are not configured or verified. Do not enter real credentials.

Follow `../engine/README.md` to build iPhoneOS dependencies and a device engine
using `PANDA_IOS_TARGET=device` and `ios/engine/build-device.sh`. For MP3,
build and supply the device audio dependencies too. Use the same verified
official CPython XCframework and pure-Python dependencies as above. Then:

```sh
ios/game/build-device.sh "$WORK/device-app" "$WORK/Python.xcframework" \
  "$WORK/testbed" "$WORK/device-engine" "$RESOURCES" "$WORK/python-deps"
```

`$WORK/device-app` must not exist and must be outside this checkout. The build
uses the `iphoneos` SDK and `CODE_SIGNING_ALLOWED=NO`; it stages a private
compile-only adaptation of CPython's framework helper that explicitly refuses
signing-enabled builds. It never changes the original framework or global
signing settings. Output is
`$WORK/device-app/DerivedData/Build/Products/Release-iphoneos/iOSTestbed.app`;
build and audit logs are `build.log` and `verification.log`. The audit checks
unsigned arm64 iPhoneOS binaries, framework markers, dependencies, and
byte-for-byte packaged inputs. An appropriate authorized signing and
provisioning workflow would be required for installation or distribution;
this tooling intentionally does not provide one. Distribution also requires
all applicable licenses and notices, including FFmpeg's LGPL obligations.
