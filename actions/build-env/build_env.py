"""Export the build environment for a C/C++ build's later steps.

Reads the action's inputs from the environment and writes to $GITHUB_ENV and $GITHUB_PATH;
runs on every runner.

PARALLEL=true   build on every core: CMAKE_BUILD_PARALLEL_LEVEL, and MAKEFLAGS=-j off Windows
                (nmake reads MAKEFLAGS too, and rejects -j). A value the caller already set is
                left alone.
CCACHE=true     route compilers through ccache (Linux, macOS and Windows) by CMake's launcher
                variables, which the Ninja and Makefile generators honour and the Visual Studio
                ones ignore. ccache knows the compiler by its contents, which survive ccache and
                the toolchain being reinstalled on every runner but change with a new compiler.
                CCACHE_BASEDIR makes paths relative, so a hit doesn't depend on where the runner
                checked out. Uses CCACHE_DIR, MAX_SIZE and SLOPPINESS.
WRAPPERS=true   with CCACHE, also put ccache's compiler-named wrappers first on PATH, for build
                systems that call compilers by name (CCACHE_WRAPPERS, default /usr/lib/ccache on
                Linux, Homebrew's libexec on macOS; ccache has none on Windows). Not for CMake: it
                finds the wrapper as its compiler, and ccache then knows the compiler by its own
                binary instead.
TOOLS=DIR       put ci-phase, ci-clang-tidy, ci-cppcheck, ci-headers, ci-sanitize, ci-cpp-coverage,
                ci-mutation, ci-msix and ci-apk on PATH: bash launchers in $RUNNER_TEMP/ci-tools
                that run DIR/ci_phase.py and the others with this Python, and on Windows .cmd launchers beside them, which programs other
                than bash can start.
"""

import os
import sys
from pathlib import Path

TOOLS = ("ci_phase", "ci_clang_tidy", "ci_cppcheck", "ci_headers", "ci_sanitize", "ci_cpp_coverage", "ci_mutation",
         "ci_msix", "ci_apk")

# The runners ccache is set up on, and where each one's ccache keeps its
# compiler-named wrappers. On macOS the action passes CCACHE_WRAPPERS from
# `brew --prefix`; this is Apple silicon's. Windows' ccache ships none.
CCACHE_WRAPPERS = {"Linux": "/usr/lib/ccache", "macOS": "/opt/homebrew/opt/ccache/libexec", "Windows": None}


def append(env, variable, lines):
    """Add lines to the file the environment variable names."""
    with open(env[variable], "a", encoding="utf-8") as out:
        out.writelines(f"{line}\n" for line in lines)


def install_tools(env):
    """Write launchers for the TOOLS scripts to $RUNNER_TEMP/ci-tools and put it on PATH."""
    tools = env["TOOLS"]
    bin_dir = Path(env.get("RUNNER_TEMP", "/tmp")) / "ci-tools"
    bin_dir.mkdir(parents=True, exist_ok=True)
    for tool in TOOLS:
        launcher = bin_dir / tool.replace("_", "-")
        launcher.write_text(f'#!/usr/bin/env bash\nexec "{sys.executable}" "{Path(tools, tool)}.py" "$@"\n',
                            encoding="utf-8")
        launcher.chmod(0o755)
        if env.get("RUNNER_OS") == "Windows":
            launcher.with_suffix(".cmd").write_text(f'@"{sys.executable}" "{Path(tools, tool)}.py" %*\r\n',
                                                    encoding="utf-8", newline="")
    append(env, "GITHUB_PATH", [str(bin_dir)])
    print(f"{', '.join(tool.replace('_', '-') for tool in TOOLS)} in {bin_dir}")


def set_parallel(env):
    """Export a job count of the cores for CMake, and for make off Windows, unless already set."""
    cores = env.get("NUMBER_OF_PROCESSORS") or str(os.cpu_count() or 2)
    lines = []
    if not env.get("CMAKE_BUILD_PARALLEL_LEVEL"):
        lines.append(f"CMAKE_BUILD_PARALLEL_LEVEL={cores}")
    if env.get("RUNNER_OS") != "Windows" and not env.get("MAKEFLAGS"):
        lines.append(f"MAKEFLAGS=-j{cores}")
    append(env, "GITHUB_ENV", lines)
    print(f"Building with {cores} jobs")


def set_ccache(env):
    """Export ccache's settings and CMake's launchers, and its wrappers if asked; Linux, macOS and Windows."""
    runner = env.get("RUNNER_OS")
    if runner not in CCACHE_WRAPPERS:
        print(f"ccache is set up on Linux, macOS and Windows runners only; not on {runner or 'this runner'}")
        return
    append(env, "GITHUB_ENV", [
        f"CCACHE_DIR={env['CCACHE_DIR']}",
        f"CCACHE_BASEDIR={env['GITHUB_WORKSPACE']}",
        f"CCACHE_MAXSIZE={env['MAX_SIZE']}",
        f"CCACHE_SLOPPINESS={env['SLOPPINESS']}",
        "CCACHE_COMPRESS=true",
        # Not mtime, the default: ccache and the toolchain are installed afresh on every
        # runner, so their times differ every run and nothing would hit. Hashing a compiler's
        # contents is done once per runner; ccache's inode cache keeps the answer.
        "CCACHE_COMPILERCHECK=content",
        "CMAKE_C_COMPILER_LAUNCHER=ccache",
        "CMAKE_CXX_COMPILER_LAUNCHER=ccache",
    ])
    if env.get("WRAPPERS") == "true":
        wrappers = env.get("CCACHE_WRAPPERS") or CCACHE_WRAPPERS[runner]
        if wrappers:
            append(env, "GITHUB_PATH", [wrappers])
        else:
            print(f"::warning title=No ccache wrappers::ccache has no compiler-named wrappers on {runner}; "
                  "ccache-wrappers is ignored there, and CMake's launcher still routes compiles through ccache")
    print(f"ccache: {env['CCACHE_DIR']}, up to {env['MAX_SIZE']}, sloppiness {env['SLOPPINESS']}")


def main(env=None):
    """Set up whichever of TOOLS, PARALLEL and CCACHE the environment asks for."""
    env = os.environ if env is None else env
    if env.get("TOOLS"):
        install_tools(env)
    if env.get("PARALLEL") == "true":
        set_parallel(env)
    if env.get("CCACHE") == "true":
        set_ccache(env)
    return 0


if __name__ == "__main__":
    sys.exit(main())
