# Android and iOS

[`cpp-build`](cpp.md#cpp-build) cross-compiles C and C++ for phones with the SDKs GitHub's runners
already have. Each target has a CMake toolchain file that reads the job's inputs, so the build
command names nothing else.

## Android

`android-abi` sets the NDK up on a Linux runner for one ABI: `arm64-v8a` (every current phone),
`armeabi-v7a`, `x86_64` (the emulator), `x86` or `riscv64`. For several, pass a matrix.

```yaml
with:
  android-abi: arm64-v8a
  android-api: "24"
  android-ndk-version: "27"
  build-command: |
    cmake -S . -B build -G Ninja -DCMAKE_TOOLCHAIN_FILE="$ANDROID_TOOLCHAIN_FILE"
    cmake --build build
    ci-apk --manifest android/AndroidManifest.xml --lib build/libapp.so --assets assets \
      --target-api 36 --version-name 1.0 --version-code "$GITHUB_RUN_NUMBER" --out build/app.apk
  os-floors: android:24
  artifact: app-android
  artifact-path: build/app.apk
```

- **`android-api`** is the oldest API level the binaries run on. One the NDK doesn't support for the
  ABI fails the job; the NDK alone would quietly build for another.
- **`android-ndk-version`** is a major the runner has, or a whole version such as `27.3.13750724`,
  which `sdkmanager` installs when missing. Without it, the build moves to a new NDK when GitHub
  changes the runner's default.
- **The toolchain file** is the NDK's own, given the ABI and API level, and builds for 16 KB pages,
  which Google Play requires. The NDK's options, such as `-DANDROID_STL=c++_shared`, still work.
- **Other build systems** have `ANDROID_NDK_HOME`, `ANDROID_ABI` and `ANDROID_PLATFORM`. An app
  with Java or Kotlin builds with Gradle, which the runner also has; its own `ndkVersion` and
  `abiFilters` then decide the target.

### `ci-apk`

`ci-apk` is on `PATH` in every `cpp-build` job, and packages a native app, one with no Java of its
own that starts through Android's `NativeActivity`, without Gradle. It adds `libc++_shared.so` when
a library needs it, aligns the APK and signs it. It fails on what Android otherwise shows only by
refusing the app or killing it at launch:

- a library built for another ABI, or not aligned for 16 KB pages;
- a library that needs one neither packaged nor part of Android at that API level;
- a manifest without `android:hasCode="false"`, whose `NativeActivity` names a library that isn't
  packaged, or whose `minSdkVersion` is older than the libraries were built for.

`--keystore FILE` signs with the caller's key, whose password is `APK_KEYSTORE_PASSWORD` (from a
secret). Without one, a new throwaway key signs it: the APK installs, but not as an update over
one another run signed. `--res` packages a resource directory, for a launcher icon.

## iOS

`ios-sdk` sets Xcode up on a macOS runner: `iphoneos` for devices, or `iphonesimulator`.

```yaml
with:
  runs-on: macos-15
  ios-sdk: iphoneos
  ios-deployment-target: "15.0"
  xcode-version: "26.3"
  build-command: |
    cmake -S . -B build -G Ninja -DCMAKE_TOOLCHAIN_FILE="$IOS_TOOLCHAIN_FILE"
    cmake --build build
    mkdir -p build/Payload && cp -R build/App.app build/Payload/
    (cd build && zip -qry App.ipa Payload)
  os-floors: ios:15.0
  artifact: app-ios
  artifact-path: build/App.ipa
```

- **`ios-deployment-target`** is the oldest iOS the binaries run on.
- **`xcode-version`** picks one of the image's Xcodes, and with it the iOS SDK. It works for macOS
  builds too.
- **The toolchain file** builds for arm64, and keeps CMake from finding Homebrew's libraries, which
  are macOS's. CMake makes each executable an `.app`.
- **Signing:** nothing is signed, so an `.ipa` made this way is for tools that sign it when they
  install it. TestFlight and the App Store need the caller's own certificate and profile.
