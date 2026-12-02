# Experimental iOS Simulator game host

This is a **loopback-only development experiment**, not a production launcher
or supported port. It bundles the real game code and
expanded game resources; no offline HTTP or authentication shims are used.
The local developer-account protocol is **plaintext TCP**. Never connect this
build to a remote server or use real credentials. The account name is fixed
to `ios-simulator-smoke`.

The host runs CPython and Panda on the UIKit main thread and experimentally
pumps the UIKit run loop from Panda. Each frame drains every pending UIKit
source (bounded per frame), so touch moves arrive live rather than one per
frame lagging behind the finger. Physical-device touch input, lifecycle,
audible output, production authentication, certificates and real network play
are not established.
An isolated simulator retry crashed in `EAGLGraphicsWindow::open_window`;
startup is not yet reliable.
The host pauses Panda's frame loop while UIKit reports the application
inactive, continuing to pump UIKit until it becomes active again. This guard
has simulator-build and standalone simulator CPython unit coverage with mocked
activity states only; real interruptions, background suspension, reconnects
and resume are not verified.
The host also contains a game-local UIKit text editor for existing DirectEntry
fields; see [Native text input](#native-text-input). It does not change desktop
DirectGUI. Multitouch gameplay uses the separate engine touch bridge and
[on-screen controls](#on-screen-controls).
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
  integrated APPLE BGRA, pointer event, EAGL multitouch/focus cancellation and
  Direct auto-interest fixes,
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

## Native text input

`ios_game_keyboard.py` observes the actual `PGItem.getFocusItem()` and resolves
it through DirectGUI's live widget registry, including DirectEntry subclasses
such as typed chat. It does not replace focus callbacks or patch the engine.
Focusing a visible, enabled entry opens a native text field above the game.
UIKit owns composition, selection and the software keyboard; only committed
text is transferred, as Unicode code points, through the window's real
`GraphicsWindowInputDevice.keystroke` and paired Backspace/Enter button events.
Panda therefore retains entry width/overflow checks, capitalization,
type/erase handlers and existing submit commands. The native editor mirrors
Panda's resulting text after input traverses the data/event loop.

Return submits through Panda once, then drops focus after event traversal.
The native **Hide** button dismisses without submitting or clearing text.
Entry focus loss, hiding, disabling or destruction removes the editor.
Application interruption resigns the native responder; resuming must not
reopen it until the entry is focused again. Queued input is tagged with a
focus session so a field switch cannot send stale text to another field.
No text is logged by the bridge. Password-like `obscured` entries use UIKit
secure text entry.

This is a single-line native editor, also used for the game's two-line pirate
name display; Return is submit, not newline. The keyboard can cover game UI;
automatic game-camera/layout avoidance is not implemented. Unicode transport
does not guarantee glyph availability or that game/server name/chat policies
accept every character. Unit coverage exercises Unicode replacement/deletion,
queued submit ordering, stale focus and dismissal; it does not certify
physical-device input, IME candidate selection, dictation or accessibility.
These require interactive simulator/device checks.

## On-screen controls

The local avatar creates the overlay automatically on iOS. Set
`want-touch-controls #f` to disable it; desktop input is unchanged.
Rebuild the engine with the EAGL multitouch patch before staging the game.
Staging rejects engines missing the touch bridge or focus-loss cancellation.
The controls consume independent `poc-touch-begin/move/end/cancel` pointer
events, not simulated keyboard presses for movement:

* Left stick: on foot and swimming, up/down walks forward/back and
  left/right **strafes** (`slideLeft`/`slideRight`); diagonals combine both
  (up-left = forward + strafe left). Only the swipe camera turns the pirate.
  At a ship's wheel left/right turns the wheel, pushing ahead raises the
  sails (auto-sail, like W) and pulling back lowers them (like S). On a
  cannon the stick aims. A touch in the lower-left zone that misses other
  controls (and the chat button) centers a floating stick under the finger;
  the base follows a drag past its rim and returns home on release.
  Directions use 8 sectors, so a mostly-forward push does not strafe.
* **LOOK**, or a swipe starting outside every control: drag to rotate the
  walking/sailing camera horizontally (touch never tilts it up/down) or aim
  a cannon, retaining the cannon's aim limits and inversion setting. Swipes
  only turn after a small slop so short taps still click the world/GUI.
  While the pirate moves (walking or strafing) a swiped-aside camera's
  heading is handed to the pirate, so they head where the camera looks
  without the view jumping back. At the helm a look stops the camera
  snapping back behind the ship until the player sails ahead again.
* **DRAW / ATTACK / FIRE** (action): existing Control key — draws the
  weapon on land, attacks/charges in battle, fires a cannon.
* **JUMP**: held jump input (on foot only).
* **USE**: existing Shift proximity interaction (boarding, using a cannon or
  the wheel, dropping a treasure).
* **BACK**: existing Escape action (sheathe in battle, leave a cannon/helm,
  end an interaction).
* **CHAT**: existing Enter action; opens typed chat, which raises the iOS
  keyboard through the native keyboard bridge.

Buttons shown per mode: roam and battle — all; treasure roam — no action;
emote — stick, look, jump, chat (moving ends the emote); swimming — stick,
look, use, chat; helm — stick, look, back, chat; cannon — stick, look, FIRE,
back, chat. Elsewhere (cutscenes, death, menus) the overlay is hidden. The
right-hand buttons hide while the sea chest or social panel is open.

The first finger is also Panda's emulated mouse, so in battle and on a
cannon a full-screen catcher frame below all other GUI swallows world
`mouse1` (a swipe would otherwise attack or fire); HUD buttons above it
still take taps.

Layout: positions are offsets from the safe-area bottom corners (insets from
`base.safeArea`; controls are parented to the raw `Ns` corners and add the
insets themselves) and grow with the GUI-scale option. At scale 1 every
disc is >= 0.18 units across, >= 0.04 apart, and >= 0.06 clear of the safe
edges, chat panel/button, gold/options/weapon row, journal, sea-chest icon
column, radar, tracked quest, status panel and, on 4:3 screens, the
bottom-center skill tray and charge meter (checked at 2.16:1, 2:1 and 4:3).
Landscape 2.16:1 centers (aspect2d, origin bottom-left of the screen):
stick home (0.62, 0.94); right column 1 at x 3.74 — action z 0.79, look
1.08; column 2 at x 3.48 — jump 0.52, use 0.78, back 1.04; chat (3.24, 1.07).

Touch targets extend slightly beyond the visible discs. When target padding
overlaps, the nearest center relative to its disc radius wins. This is
forgiving geometric targeting inspired by touch keyboards, not Apple's private
prediction algorithm, learned behavior, or automatic gameplay actions.
The suppression frames cover the same padded regions so near-miss touches
do not also click/fire into the scene. Each finger keeps its initial control
until release/cancellation; another finger cannot steal a held control.
Buttons highlight while held and the stick shows its clamped position.
Separate engage/release deadzones prevent stick jitter near a threshold.

Controls hide and release their inputs during cutscenes, transitions, modal
interfaces, visible/enabled keyboard focus, and reported window focus loss.
Focus left on a destroyed entry (Panda keeps reporting it) does not count, and
`guiMgr.ignoreAllKeys` (set by the tutorial for GUI hotkeys) does not block
movement.
Changes of mode family (on foot, helm, cannon), viewport size or safe area
cancel current gestures; touch again to resume. Within a family (for example
drawing a weapon while walking) held touches continue, and only buttons that
disappear are released. Movement
uses a separate InputState source, so releasing a touch does not clear a held
hardware key. The overlay is destroyed with the local avatar.

Run the controller regressions with:

```sh
python3 -m unittest tests.pirates.piratesgui.test_touch_controls
```

These regressions cover targeting, simultaneous controls, cancellation,
orientation changes, focus/modal gating, camera deltas, input balancing,
per-mode mappings (strafe vs. turn, auto-sail, catcher) and layout clearance
against measured HUD rects. They do not certify physical-device ergonomics or
end-to-end live gameplay; those still require interactive device testing.

## Unsigned iPhoneOS compile-only app

This separate path builds and audits an **unsigned** arm64 iPhoneOS `.app`.
The build itself does not sign, provision or install the app; see
"Installing on your own iPhone" below. It is not a distributable IPA.
The bootstrap targets `127.0.0.1` unless `POC_IOS_SERVER` names another host;
a phone's loopback is the phone itself, not the development server on the
Mac. Device builds log in as `ios-device-dev` so they do not displace the
simulator's `ios-simulator-smoke` session. Do not enter real credentials.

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

### Installing on your own iPhone (development only)

1. Sign in to Xcode (Settings → Accounts) with your Apple ID; a free personal
   team works. Enable Developer Mode on the phone and trust this Mac.
2. Create a development provisioning profile for
   `org.piratesonlineclassic.iosdev` that includes the phone, for example by
   running any Xcode app with that bundle identifier on the phone once.
3. Expose the loopback server's client port on this Mac's LAN address (only
   port 6667 is forwarded; Astron's internal ports stay on loopback), and keep
   it running while playing:

   ```sh
   ios/game/forward-lan.py "$(ipconfig getifaddr en0)"
   ```

4. Build with the Mac's LAN address, then sign a copy, install and launch:

   ```sh
   POC_IOS_SERVER="$(ipconfig getifaddr en0)" ios/game/build-device.sh "$WORK/device-app" ...
   ios/game/install-device.py "$WORK/device-app" --device "Caleb’s iPhone"
   ```

`install-device.py` leaves the audited unsigned app untouched. It signs a copy
in `$WORK/device-app/Signed` with the only Apple Development identity (or
`--identity`) and the newest matching profile (or `--profile`), then uses
`devicectl` to install and launch it. The phone must be on the same network;
iOS asks for local-network permission on first launch.

Launch normally (not with `devicectl --console` or a debugger attached; touches
were not delivered under the console). Each run writes
`Documents/PiratesOnlineClassic/logs/ios-<time>-<pid>.log` (newest 10 kept)
with output, tracebacks, stall stack dumps, touch/movement events and a
heartbeat including the touch controls' gating state. Copy them with:

```sh
xcrun devicectl device copy from --device "$UDID" --domain-type appDataContainer \
  --domain-identifier org.piratesonlineclassic.iosdev \
  --source Documents/PiratesOnlineClassic/logs --destination "$OUT"
```

Set `POC_IOS_CONSOLE_OUTPUT=1` to keep output on the console instead.

### Ad Hoc builds for testers

`.github/workflows/build-ios.yml` builds, signs and publishes the app for the
website's `/ios` page. Signing needs these repository secrets:

| Secret | What |
|---|---|
| `IOS_DISTRIBUTION_P12` | Apple Distribution certificate and private key exported from Keychain Access as a `.p12`, base64 encoded (`base64 -i cert.p12 \| pbcopy`). |
| `IOS_DISTRIBUTION_P12_PASSWORD` | The `.p12` export password. |
| `ASC_ISSUER_ID`, `ASC_KEY_ID` | From App Store Connect → Users and Access → Integrations → App Store Connect API (team key, Developer role or higher). |
| `ASC_PRIVATE_KEY` | The contents of that key's `AuthKey_<key id>.p8`. |

With the API key, `ci-adhoc-signing.sh` makes a fresh Ad Hoc profile
(`adhoc_profile.py`) with every enabled iPhone and iPad on the account for each
build; without it, a fixed base64 profile in `IOS_ADHOC_PROFILE` is used.

Players register their own iPhone on the website (one per account, see its
`ios.registration` config): it adds the device through the same API key and
starts `.github/workflows/resign-ios.yml`, which re-signs the published build
with a new profile and points `ios.json` at it. Apple allows 100 iPhones per
membership year, and removing one doesn't free its slot until the membership
renews.
