"""Set an Android NDK up to cross-compile for one ABI and API level.

Reads ABI, API, NDK_VERSION, TOOLCHAIN and the runner's ANDROID_HOME from the environment, and
writes to $GITHUB_ENV. NDK_VERSION is a major, which picks the newest installed release of it, or
a whole version, which sdkmanager installs when it is missing; empty takes the runner's default,
ANDROID_NDK_HOME. The ABI and API level are checked against what the NDK says it supports, since
its toolchain file raises an API level that is too low without failing.
"""

import json
import os
import re
import subprocess
import sys
from pathlib import Path


class SetupError(Exception):
    """An NDK, ABI or API level that won't do, with what to print."""


def version_key(name):
    """A dotted version's numbers, to compare by."""
    return tuple(int(part) for part in name.split("."))


def installed(sdk):
    """The NDK versions under sdk, oldest first."""
    names = [path.name for path in (sdk / "ndk").glob("*") if re.fullmatch(r"[\d.]+", path.name)]
    return sorted(names, key=version_key)


def install(sdk, version, run):
    """Have the SDK's own sdkmanager install one NDK, which it checks against Google's list."""
    manager = sdk / "cmdline-tools" / "latest" / "bin" / "sdkmanager"
    result = run([str(manager), "--install", f"ndk;{version}"], input="y\n", text=True, check=False)
    if result.returncode != 0 or version not in installed(sdk):
        raise SetupError(f"sdkmanager could not install ndk;{version}")


def find_ndk(env, run):
    """The NDK's directory for NDK_VERSION, installing it if it is a whole version that is missing."""
    if not env.get("ANDROID_HOME"):
        raise SetupError("ANDROID_HOME is not set: this needs a runner with the Android SDK, not a container")
    sdk, version = Path(env["ANDROID_HOME"]), env.get("NDK_VERSION", "")
    if not version:
        if not env.get("ANDROID_NDK_HOME"):
            raise SetupError("the runner names no default NDK in ANDROID_NDK_HOME; give a version")
        return Path(env["ANDROID_NDK_HOME"])
    if re.fullmatch(r"\d+\.\d+\.\d+", version):
        if version not in installed(sdk):
            install(sdk, version, run)
        return sdk / "ndk" / version
    matching = [name for name in installed(sdk) if name.split(".")[0] == version]
    if not matching:
        raise SetupError(f"no NDK {version} is installed, only {', '.join(installed(sdk)) or 'none'}; "
                         "a whole version, such as 27.3.13750724, is installed when missing")
    return sdk / "ndk" / matching[-1]


def check_target(ndk, abi, api):
    """Fail unless the NDK builds for abi at API level api."""
    abis = json.loads((ndk / "meta" / "abis.json").read_text(encoding="utf-8"))
    platforms = json.loads((ndk / "meta" / "platforms.json").read_text(encoding="utf-8"))
    if abi not in abis:
        raise SetupError(f"android-abi must be one of {', '.join(sorted(abis))}, not '{abi}'")
    oldest, newest = max(platforms["min"], abis[abi].get("min_os_version", 0)), platforms["max"]
    if not api.isdigit() or not oldest <= int(api) <= newest:
        raise SetupError(f"android-api must be {oldest} to {newest} for {abi} with NDK {ndk.name}, not '{api}'")


def main(env=None, run=subprocess.run):
    """Export the NDK and the target; 1, with an error annotation, when they won't do."""
    env = os.environ if env is None else env
    try:
        ndk = find_ndk(env, run)
        check_target(ndk, env["ABI"], env["API"])
    except SetupError as error:
        print(f"::error::{error}")
        return 1
    names = {"ANDROID_NDK_HOME": ndk, "ANDROID_NDK_ROOT": ndk, "ANDROID_NDK": ndk, "ANDROID_ABI": env["ABI"],
             "ANDROID_PLATFORM": f"android-{env['API']}", "ANDROID_TOOLCHAIN_FILE": env["TOOLCHAIN"]}
    with open(env["GITHUB_ENV"], "a", encoding="utf-8") as out:
        out.writelines(f"{name}={value}\n" for name, value in names.items())
    print(f"NDK {ndk.name} for {env['ABI']}, API level {env['API']} and newer")
    return 0


if __name__ == "__main__":
    sys.exit(main())
