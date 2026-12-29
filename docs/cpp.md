# C and C++

| Workflow | Inputs (defaults) | Caller grants |
|---|---|---|
| `cpp-build.yml` | `build-command`, `runs-on` (ubuntu-latest), `container`, `submodules` (false), `fetch-depth` (2), `sparse-checkout`, `local-tag`, `apt-packages`, `brew-packages`, `msvc` (false), `msvc-arch` (x64), `msvc-uwp` (false), `llvm-version`, `llvm-on-path` (false), `cmake-version`, `macos-deployment-target`, `android-abi`, `android-api` (24), `android-ndk-version`, `ios-sdk`, `ios-deployment-target` (15.0), `xcode-version`, `openorbis-version`, `devkitpro`, `linux-image`, `classic-mac` (false), `cache-paths`, `cache-key-files`, `cache-key`, `dependency-package`, `save-caches` (true), `rolling-cache-paths`, `ccache` (false), `ccache-wrappers` (false), `ccache-max-size` (500M), `ccache-sloppiness` (PCH-friendly), `parallel` (true), `timeout-minutes` (90), `test-command`, `artifact`, `artifact-path`, `os-floors`, `os-floor-paths` (artifact-path) | `contents: read` |
| `publish-dependencies.yml` | `package`, `runs-on` (ubuntu-latest) | `packages: write` |
| `prune-caches.yml` | `runs-on` (ubuntu-latest), `dry-run` (false) | `actions: write`, `pull-requests: read` |
| `windows-test.yml` | `artifact`, `runs-on` (windows-latest), `page-heap` (true), `timeout` (300), `timeout-minutes` (30) | `contents: read` |
| `inno-setup.yml` | `runs-on` (windows-latest), `script`, `version`, `version-define` (AppVersion), `output-dir` (dist), `smoke-test`, `artifact`, `inno-setup-version` (the one pinned here) | `contents: read` |

## `cpp-build`

`cpp-build` runs the repo's own build and test commands in bash on any runner (Git Bash on Windows),
so it fits CMake, a `Setup.py` or a packaging script alike. Around them it installs `apt-packages`
on Linux and `brew-packages` on macOS, puts MSVC on `PATH` with `msvc` (found with vswhere, so no
edition path is hard-coded), installs an LLVM release with `llvm-version` (on Linux, versioned
packages from apt.llvm.org beside the runner's clang, libc++ included, so the build names
`clang++-23` and the like; on Windows, the newest `N.x.y` from LLVM's own archive, checked against
the sha256 GitHub gives for it, with its `clang-cl`, `lld-link` and `clang-tidy` first on `PATH`,
for when Visual Studio's STL needs a newer clang than the image has), restores `cache-paths` keyed
on `cache-key-files`, and uploads `artifact-path` as `artifact`. The cache is named by `cache-key`,
or else the artifact name, so a CI build and a release build of the same thing can share one.
`container` runs the whole job inside an image on a Linux runner, which is how a toolchain that
ships as an image builds here. Console homebrew has inputs of its own: `openorbis-version` for the
[PS4](homebrew/ps4.md), `devkitpro` for the [Switch](homebrew/switch.md), and `msvc-uwp` with
`ci-msix` for the [Xbox](homebrew/xbox.md). So do phones, `android-abi` and `ios-sdk` on the
[Android and iOS](mobile.md) page, and `classic-mac` for [classic Mac OS](homebrew/classic-mac.md).
For several platforms or configurations, the caller passes a matrix:

```yaml
build:
  uses: NearlyTRex/Workflows/.github/workflows/cpp-build.yml@<sha> # vX
  permissions:
    contents: read
  strategy:
    matrix:
      os: [ubuntu-latest, windows-latest]
  with:
    runs-on: ${{ matrix.os }}
    msvc: ${{ matrix.os == 'windows-latest' }}
    build-command: cmake -S . -B build && cmake --build build --config Release
    test-command: ctest --test-dir build -C Release --output-on-failure
```

Builds use every core: `parallel` sets `CMAKE_BUILD_PARALLEL_LEVEL`, and `MAKEFLAGS=-j` off
Windows, where plain `make` would otherwise run one job at a time.

With `ccache: true` on Linux, macOS and Windows runners, it also installs ccache and routes CMake's
compilers through it with CMake's launcher setting, so a build only recompiles what changed
since the last run. Each run saves its ccache under a new key and the next restores the newest
one, so the cache follows the code, and the hit rate is printed after the build. A run where
under 1% of the compiles missed saves nothing, as what it restored is as good. A failed or
cancelled run saves too: it started from the newest cache and only added to it, and a job whose
cold build outlasts `timeout-minutes` gets further each run instead of starting cold every time.

ccache knows a compiler by the contents of its binary, not by its modification time, ccache's
default. Every runner installs ccache and often the toolchain afresh, so their times are new
on every run and nothing would hit; the contents stay the same until the compiler changes.

- **Other build systems:** `ccache-wrappers: true` also puts ccache's compiler-named wrappers
  first on `PATH`, for a make or autotools build that calls `cc` or `clang` by name.
- **Not with CMake:** CMake then finds a wrapper as its compiler, so every compile runs ccache
  twice and ccache knows the compiler by its own binary instead, which on macOS changes with
  every Homebrew install and never hits.
- **macOS:** `/usr/bin/clang` is a small trampoline into Xcode that stays the same when Xcode
  changes. Name the compiler `xcrun --find` gives, so ccache sees the real one.
- **Windows:** ccache's own Windows build is installed, pinned by sha256. Build with Ninja and
  `msvc: true` (or clang-cl): the Visual Studio generators ignore CMake's launcher, so nothing
  is cached. Debug builds also need their debug info in the objects, `/Z7`, which
  `CMAKE_MSVC_DEBUG_INFORMATION_FORMAT=Embedded` gives with CMake 3.25 or later; ccache can't
  cache `/Zi`, whose compiles all write to one shared PDB. The linker still writes a PDB.
  `ccache-wrappers` has no effect there, as ccache ships no wrappers for Windows. MSVC records
  the source path in each object, so ccache hashes the build directory too: keep it the same
  from run to run, as a preset's fixed `binaryDir` does.

When a build fills `ccache-max-size`, ccache evicts entries as it goes and the saved cache
holds only the end of the build, so the next run misses on the rest. The stats step then
warns, with the size to raise.

By default ccache refuses compiles that use a precompiled header, so `ccache-sloppiness`
defaults to `pch_defines,time_macros,include_file_mtime,include_file_ctime`, which accepts
them and ignores the fresh file times every checkout has. With clang, also build the header
with `-Xclang=-fno-pch-timestamp`: otherwise each rebuilt `.pch` differs from the last, and
every file that includes it misses. The stats list any calls still uncacheable, and why.

`rolling-cache-paths` gives other directories the same treatment as the ccache: saved after
every run, and the newest restored. `cache-paths` is restored only while
`cache-key-files` are unchanged and saved only by a passing run, so it suits fetched
dependencies; `rolling-cache-paths` suits caches that follow the code.

### Many targets

GitHub keeps 10 GB of caches for a repo and evicts the least recently used, so with many targets
the ones built least often, such as a release's, start cold every time. These keep a repo under it:

- **`sparse-checkout`** downloads only the files the build needs. In a large repo that saves
  minutes in every job. It takes `.gitignore`-style patterns, one a line.
- **`dependency-package`** keeps `cache-paths` in a GitHub package instead. Public packages are free,
  never evicted, and don't count towards the 10 GB. Give each target its own `cache-key`.
- **`prune-caches.yml`** deletes every cache of `cpp-build`'s but the newest of each name on each
  branch, and those of closed pull requests. Run it from a workflow of its own, on a `schedule`.
- **`save-caches: ${{ github.event_name != 'pull_request' }}`** makes pull requests use the default
  branch's caches without saving their own. Each push then recompiles all the pull request changed.

```yaml
build:
  uses: NearlyTRex/Workflows/.github/workflows/cpp-build.yml@<sha> # vX
  permissions:
    contents: read
  with:
    sparse-checkout: |
      /*
      !/docs/
    cache-key: switch
    cache-paths: build/_deps
    cache-key-files: cmake/deps.cmake
    dependency-package: myapp-dependencies
    build-command: ./build.sh

publish-dependencies:
  needs: build
  uses: NearlyTRex/Workflows/.github/workflows/publish-dependencies.yml@<sha> # vX
  permissions:
    packages: write
  with:
    package: myapp-dependencies
```

When `cache-key-files` change, the first build on the default branch makes the dependencies and
`publish-dependencies` publishes them; it is skipped on other branches. A build that finds no
package falls back to the cache, then to making them, so nothing waits for one. GitHub makes a new
package private: open it from your profile's **Packages** tab once and, under **Package settings**,
change its visibility to public. Anyone can then download it, so keep secrets and anything you
can't redistribute out of `cache-paths`.

The build and test commands also have these commands on `PATH` (Linux and macOS; `ci-phase` on
Windows too, `ci-msix`, described on the [Xbox](homebrew/xbox.md#ci-msix) page, on Windows only,
and `ci-apk`, on the [Android](mobile.md#ci-apk) page, on Linux only):

- **`ci-phase NAME COMMAND...`** runs one phase of the step as a collapsible log group, and adds
  NAME and its time to a table on the run's summary page, so a slow build shows where the time
  went. A failing phase is marked and keeps its exit status.
- **`ci-clang-tidy -p BUILD_DIR`** runs clang-tidy over `compile_commands.json`: by default every
  file under the checkout and outside BUILD_DIR, or those `--files` matches, less `--exclude`
  (regexes), with `--config-file` for one config throughout. Each file prints as it finishes,
  every diagnostic is an error annotation, and the run's summary gets the totals and the slowest
  files. With `--cache-dir` in `rolling-cache-paths`, a file is skipped while its preprocessed
  source (comments kept, so a `NOLINT` edit counts), command line, config and the clang-tidy
  version are what an earlier clean run saw, so only what a change touches is checked again.
  Failures are never cached.
- **`ci-cppcheck -p BUILD_DIR`** runs Cppcheck over the same files, chosen the same way, and finds
  what clang-tidy doesn't look for, such as a class that redeclares its parent's member. Install it
  with `apt-packages: cppcheck`.
  - **Checks:** errors, and `--enable` (`warning,performance,portability`; `style` adds advice).
  - **Baseline:** `--allowed COUNT` is how many findings there are to be. More fail, and so do
    fewer until the count is lowered, so a fix is never lost.
  - **Syntax errors:** Cppcheck stops reading a file at a macro it can't see through, so that is a
    finding too. Arguments after `--` go to Cppcheck: `-- --library=googletest` for GoogleTest
    files, `-- -DMACRO=` for one of your own.
  - **Cache:** `--cache-dir` in `rolling-cache-paths` keeps its analysis between runs.
- **`ci-headers -p BUILD_DIR`** compiles each tracked header by itself, twice over, with the flags
  of the source nearest it, and fails on one that uses a name it doesn't include or has no guard.
  Such a header works until someone reorders the includes above it. `--files`, `--exclude` and
  `--allowed` work as they do for `ci-cppcheck`. Leave out a header meant for another platform.
- **`ci-sanitize --setup COMMAND --build COMMAND -- TEST COMMAND`** builds and tests with the
  compiler's sanitizers, once each for memory errors and leaks (`address`), undefined behaviour
  (`undefined`) and data races (`thread`), or the ones each `--with` names. With CMake the three
  are `"cmake -B {build}"`, `"cmake --build {build}"` and `ctest --test-dir {build}`.
  - **Folders:** `{build}` is each run's own, `build-sanitize-NAME`.
  - **Reports:** any report fails it, even one from a program whose test passes or expects a
    failure.
  - **Flags:** they go in `CFLAGS`, `CXXFLAGS` and `LDFLAGS`, which CMake reads when it configures.
    It fails when nothing built has them, rather than testing an ordinary build.
  - **Compilers:** GCC or Clang, on Linux or macOS. Leaks are found on Linux only.
- **`ci-mutation -- TEST COMMAND`** breaks the lines a change touched, one at a time, and fails when
  the tests still pass. See [mutation testing](gates.md#mutation-testing).
- **`ci-cpp-coverage --object BINARY... -- COMMAND...`** is the C and C++ counterpart of
  `python-ci`'s coverage gate, for a build made with clang's
  `-fprofile-instr-generate -fcoverage-mapping`. It runs COMMAND, usually `ctest`, with every
  process writing a profile, merges them, and counts lines, functions, branches and regions over
  the code in each `--object`.
  - **Objects:** name the test binaries. An instrumented binary no test runs, such as the
    application itself, can be named too: its code then counts as not run, so the total covers
    the whole program rather than only what the tests link.
  - **Files:** only files under the checkout count, less those an `--exclude` regex matches in
    the absolute path, such as `/tests/` or `/_deps/`.
  - **Gate:** `--fail-under PERCENT` sets lines, functions and branches, which default to 100;
    `--fail-under METRIC=PERCENT` sets one, regions included. `0` only reports, which suits
    recording a baseline to raise from. A metric below its threshold is an error annotation and
    fails the step, and failing tests keep their own exit status.
  - **Report:** the log lists every file short of 100% in a gated metric, most missed lines
    first, and the run's summary gets the totals and the first 50 of those files.
  - **Tools:** `llvm-cov` and `llvm-profdata` from `PATH` (Ubuntu's `llvm` package), or
    `--llvm-cov` and `--llvm-profdata`, or `LLVM_COV` and `LLVM_PROFDATA`. They must match the
    clang that built the binaries.

```yaml
with:
  apt-packages: cmake clang clang-tidy llvm ninja-build
  rolling-cache-paths: .tidy-cache
  build-command: |
    ci-phase Configure cmake -S . -B build -G Ninja -DCMAKE_EXPORT_COMPILE_COMMANDS=ON \
      -DCMAKE_CXX_COMPILER=clang++ "-DCMAKE_CXX_FLAGS=-fprofile-instr-generate -fcoverage-mapping" \
      -DCMAKE_EXE_LINKER_FLAGS=-fprofile-instr-generate
    ci-phase Build cmake --build build
    ci-phase Tidy ci-clang-tidy -p build --cache-dir .tidy-cache
  test-command: |
    ci-phase Coverage ci-cpp-coverage --object build/app_tests --exclude /tests/ \
      -- ctest --test-dir build --output-on-failure
```

A release build that stamps `git describe` into the binary should pass `local-tag:` with
`release-check`'s `tag` output. `release.yml` only tags the commit once the builds are done, so
otherwise the binary names a bare commit instead of the release. The tag is created in the
build's checkout only and never pushed.

### Building for older systems

A binary asks for the system that built it: the runner's glibc and libstdc++ on Linux, its macOS
release on a Mac. When GitHub moves a label such as `ubuntu-latest` to a new image, every release
built after it stops starting on the older systems, and nothing fails until a player reports it.
Name a versioned runner, and hold what ships to a floor:

- **`os-floors`** checks every binary in `os-floor-paths` (default `artifact-path`) after the
  tests and before the upload, and fails the job when one needs more than a floor allows. `.zip`,
  `.apk`, `.aab`, `.ipa` and `.tar` archives (gzip, bzip2 or xz) are opened and checked inside, so
  the archive a release attaches is what is checked. Floors are `KIND:VERSION`: `glibc:2.35` and
  any other ELF symbol version prefix such as `glibcxx:3.4.30`, `macos:11.0` and `ios:15.0` for
  each Mach-O slice's minimum, `android:24` for the API level the NDK built for, and
  `windows:10.0` for a PE's OS and subsystem versions. A floor no binary was checked against fails
  too, so a path that holds none is caught.
- **`linux-image: ubuntu-22.04`** runs the job in Ubuntu 22.04 (glibc 2.35), from an image
  pinned here that has git, with python3 installed for the workflow's own steps. Everything
  else comes from `apt-packages`, so name a C++ standard library new enough for the compiler,
  such as `g++-12` for clang 18. `self-tool-versions` says when the image has a newer build.
- **`llvm-on-path`**, with `llvm-version`, puts that release's unversioned `clang`, `clang++`,
  `clang-tidy` and `lld` first on `PATH`, for builds and presets that name plain `clang`. On
  Windows the release is always first on `PATH`, since its tools carry no version.
- **`cmake-version`** installs that CMake release from Kitware, checked against the release's
  SHA-256 list, first on `PATH`: an old image's CMake is often older than a project's presets.
- **`macos-deployment-target`** sets `MACOSX_DEPLOYMENT_TARGET`, which clang, CMake and
  `configure` scripts read. Unset, they target the runner's own macOS.

```yaml
with:
  runs-on: ubuntu-24.04
  linux-image: ubuntu-22.04
  llvm-version: "18"
  llvm-on-path: true
  cmake-version: 3.28.3
  apt-packages: ninja-build g++-12
  build-command: ./package.sh
  artifact: app-linux
  artifact-path: dist/*.tar.gz
  os-floors: glibc:2.35 glibcxx:3.4.30
```

## `windows-test`

`windows-test` runs test programs built somewhere else on Windows itself. A mingw-w64 cross build
otherwise only ever runs under wine, whose loader and heap are not Windows', so a fault that crashes
it for a player can pass there.

- **Input:** `artifact` names an uploaded folder of programs with the DLLs and data files they
  need beside them, usually from a `cpp-build` job's `artifact` input. Every `.exe` in it runs
  with the folder as its working directory, for `timeout` seconds at most.
- **Page heap:** with `page-heap`, gflags gives each program full page heap first: every
  allocation ends against an inaccessible page, so an overrun or a use after free faults at the
  instruction that did it rather than corrupting a neighbour.
- **Report:** a program that fails runs again under cdb, which prints the fault and the stack.
  Each program is a log group and each failure an error annotation, and the run's summary gets a
  row per program.

```yaml
build-windows-tests:
  uses: NearlyTRex/Workflows/.github/workflows/cpp-build.yml@<commit sha> # vX.Y.Z
  with:
    apt-packages: cmake clang ninja-build g++-mingw-w64-x86-64
    build-command: cmake --preset windows-cross && cmake --build --preset windows-cross --target test-bundle
    artifact: windows-tests
    artifact-path: build/windows-cross/test-bundle
windows-test:
  needs: build-windows-tests
  uses: NearlyTRex/Workflows/.github/workflows/windows-test.yml@<commit sha> # vX.Y.Z
  with:
    artifact: windows-tests
```

## `inno-setup`

`inno-setup` compiles a Windows installer on `windows-latest`, passing `version` as
`/DAppVersion=...`, then runs the repo's `smoke-test` PowerShell and, with `artifact`, uploads the
`.exe` for `release.yml` to attach. Run it in CI with a placeholder version so a broken script fails
the pull request rather than the release. Installing Inno Setup from Chocolatey is retried, since
the community feed sometimes rate-limits or times out.
