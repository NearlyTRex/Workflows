# Classic Mac homebrew

[`cpp-build`](../cpp.md#cpp-build)'s `classic-mac: true` runs the job in
[Retro68](https://github.com/autc04/Retro68)'s own image, pinned by digest in `cpp-build.yml`: GCC
and a C and C++ library for the Macs before Mac OS X, with Retro68's resource compiler, `Rez`, and
its disk image tools on `PATH`. One job can build for all three targets, each with a toolchain file
of its own:

| Toolchain file | Runs on |
|---|---|
| `RETRO68_68K_TOOLCHAIN_FILE` | 68k Macs, and PowerPC ones through their emulator |
| `RETRO68_PPC_TOOLCHAIN_FILE` | PowerPC Macs with Mac OS 7.1.2 to 9 |
| `RETRO68_CARBON_TOOLCHAIN_FILE` | PowerPC, with CarbonLib on Mac OS 8.1 to 9, or on Mac OS X |

Retro68's `add_application` makes the application, with any `.r` resource files among its sources:

```cmake
add_application(App main.cpp app.r CREATOR SMAP)
```

```yaml
with:
  classic-mac: true
  build-command: |
    cmake -S . -B build/ppc -DCMAKE_TOOLCHAIN_FILE="$RETRO68_PPC_TOOLCHAIN_FILE"
    cmake --build build/ppc
    cmake -S . -B build/68k -DCMAKE_TOOLCHAIN_FILE="$RETRO68_68K_TOOLCHAIN_FILE"
    cmake --build build/68k
  artifact: app-classic-mac
  artifact-path: |
    build/*/App.dsk
    build/*/App.bin
```

- **What to ship:** `App.dsk`, a floppy image a Mac or an emulator mounts, or `App.bin`, a
  MacBinary. `App.APPL` alone loses the resource fork on any other system, and a 68k application
  is nothing but a resource fork, so that file is empty.
- **System headers:** the image has the open-source Multiversal Interfaces, which cover the older
  Toolbox and part of Carbon. Code that needs the rest, such as Open Transport or most of Carbon,
  needs Apple's Universal Interfaces, which Apple's license keeps out of the image and this
  library: the build brings its own copy, and installs it with the image's
  `/Retro68-build/bin/docker-entrypoint.sh`, which reads `INTERFACES=universal` and
  `INTERFACESFILE`.
- **Tools:** the image is Ubuntu 22.04 with CMake 3.22 and Make. `apt-packages: ninja-build` adds
  Ninja, and `cmake-version` a newer CMake.
- **Not with** `container`, `devkitpro` or `linux-image`, which pick the job's image too.
- **Image updates:** Retro68 publishes only a `latest` tag, so `self-tool-versions.yml` checks it
  every week and fails, with the digest to move to, once a newer build is 7 days old.

What goes in an application is the caller's: the image brings the SDK and nothing else.
