# Android port build work

The first artifact is an isolated Panda3D renderer smoke app. It contains no
game assets and makes no network connection. It checks the Android Panda3D
runtime, embedded CPython, GLES2 plugin, activity startup, and landscape
surface before the game is packaged.

## Linux toolchain

The current smoke runtime is pinned in [dependencies.lock](dependencies.lock):
CPython 3.13.15 on the build host, Panda3D host tools 1.11.0 development
build 4085, Android Panda3D 1.11.0 CPython 3.13 ARM64 wheel (SHA-256 checked),
Android SDK 36, Build Tools 36.0.0, NDK 29.0.14206865, JDK 17, and bundletool
1.18.3 (SHA-256 checked). Panda's Android wheel embeds CPython, Panda3D,
GLES2, OpenAL, and OpenSSL-backed `_ssl`; this proves the upstream runtime
contents but does not yet prove certificate trust configuration or game TLS.

Install the pinned SDK components with Google's `sdkmanager`, then set
`ANDROID_SDK_ROOT` and `JAVA_HOME`:

```sh
sdkmanager --install 'platforms;android-36' 'build-tools;36.0.0' \
  'platform-tools' 'ndk;29.0.14206865'
export ANDROID_SDK_ROOT="$HOME/Android/Sdk"
export JAVA_HOME=/path/to/jdk-17
android/build-smoke.sh
```

The Android wheel corresponds to Panda3D source commit
`418d041252ab55850258012399bc63938552f65b` (2025-11-04); the local
multitouch patch applies cleanly to that source revision. Host `bdist_apps`
tools are pinned separately because Panda requires host-side deployment tools.

The build script caches the Android engine wheel, host build dependencies,
bundletool, and a development keystore outside the repository under
`~/.cache/poc-android-classic`. It creates the signed universal ARM64 APK in
`dist/android/`. The development signing key is local and must not be shared
or committed. The script reports APK bytes and its elapsed build time; run it
once with an empty `android/build` directory for a clean measurement and a
second time for an incremental measurement.

To install and inspect on an available emulator or device:

```sh
adb install -r dist/android/pirates-online-classic-smoke-arm64.apk
adb logcat -c
adb shell monkey -p online.piratesclassic.androiddev 1
adb logcat -v brief 'Panda3D:V' 'Python:V' 'AndroidRuntime:I' '*:F'
```

## Current evidence

On Linux (JDK 17, SDK 36, NDK 29.0.14206865), upstream `bdist_apps` runtime
packaging and universal ARM64 APK signing succeeded. Clean `bdist_apps`:
3 seconds; incremental `bdist_apps`: 4 seconds. End-to-end script: 5 seconds
clean and 7 seconds incremental. These are single-run wall clock observations,
not stable benchmarks. The signed APK is 54,933,180 bytes (52.4 MiB).
Signature verification passed, and manifest inspection confirmed landscape,
min API 26, target API 36, and cleartext traffic disabled.

The smoke APK was not installed or launched. The available Device panel agent
failed to start (`AgentDevice startup command failed`), so there is no emulator
screenshot, startup/frame timing, memory, installed-size, or gameplay evidence.
No Galaxy S24 Ultra or isolated development server was available. The
multitouch patch has passed `git apply --check` against the wheel's source
revision, but has not been compiled or included in this APK. Actual game
resource staging, verified TLS behavior, lifecycle/IME/insets/audio
integration, engine patch compilation, and gameplay remain open gates. Never
use production credentials or servers for development builds.
