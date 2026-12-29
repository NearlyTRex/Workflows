"""Check that a C++ build's target is one its job can build for.

Reads cpp-build's inputs from the environment: CLASSIC_MAC, ANDROID_ABI and IOS_SDK. A target's
setup is skipped on the wrong runner, which would build for the runner itself without saying so.
For classic Mac OS, writes the toolchain files' paths to $GITHUB_ENV.
"""

import os
import sys

RETRO68 = "/Retro68-build/toolchain"
RETRO68_FILES = {"68K": "m68k-apple-macos/cmake/retro68", "PPC": "powerpc-apple-macos/cmake/retroppc",
                 "CARBON": "powerpc-apple-macos/cmake/retrocarbon"}


def runner_problems(env):
    """Each target the runner's system can't build for."""
    needs = {"android-abi": ("ANDROID_ABI", "Linux"), "ios-sdk": ("IOS_SDK", "macOS")}
    return [f"{name} needs a {system} runner, not {env['RUNNER_OS']}"
            for name, (variable, system) in needs.items() if env.get(variable) and env["RUNNER_OS"] != system]


def main(env=None):
    """Annotate each problem, or export what the target needs; 1 when there is a problem."""
    env = os.environ if env is None else env
    problems = runner_problems(env)
    for problem in problems:
        print(f"::error::{problem}")
    if problems:
        return 1
    if env.get("CLASSIC_MAC") == "true":
        with open(env["GITHUB_ENV"], "a", encoding="utf-8") as out:
            out.writelines(f"RETRO68_{name}_TOOLCHAIN_FILE={RETRO68}/{path}.toolchain.cmake\n"
                           for name, path in RETRO68_FILES.items())
    return 0


if __name__ == "__main__":
    sys.exit(main())
