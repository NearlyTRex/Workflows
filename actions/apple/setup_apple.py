"""Set a macOS runner up for the Xcode, and the oldest macOS or iOS, a build asks for.

Reads XCODE_VERSION, MACOS_TARGET, IOS_SDK, IOS_TARGET and TOOLCHAIN from the environment, an
empty one asking for nothing, and writes to $GITHUB_ENV: DEVELOPER_DIR, which xcrun and so every
Apple tool reads; MACOSX_DEPLOYMENT_TARGET, which clang, CMake and configure scripts read; and
IOS_SDK, IOS_DEPLOYMENT_TARGET and IOS_TOOLCHAIN_FILE.
"""

import os
import re
import subprocess
import sys
from pathlib import Path

APPLICATIONS = Path("/Applications")
IOS_SDKS = ("iphoneos", "iphonesimulator")
VERSION = re.compile(r"\d+(\.\d+)*")


class SetupError(Exception):
    """A version or SDK that isn't there, with what to print."""


def developer_dir(version, applications):
    """The developer directory of the Xcode of that version."""
    path = applications / f"Xcode_{version}.app" / "Contents" / "Developer"
    if not path.is_dir():
        there = sorted(app.stem.removeprefix("Xcode_") for app in applications.glob("Xcode_*.app"))
        raise SetupError(f"no Xcode {version} on this image, only {', '.join(there) or 'none'}")
    return str(path)


def checked_target(name, version):
    """A deployment target, or SetupError when it isn't a version."""
    if not VERSION.fullmatch(version):
        raise SetupError(f"{name} must be a version, such as 15.0, not '{version}'")
    return version


def ios_variables(env, developer, run):
    """What a build for iOS reads, once xcrun has found the SDK in the chosen Xcode."""
    sdk = env["IOS_SDK"]
    if sdk not in IOS_SDKS:
        raise SetupError(f"ios-sdk must be {' or '.join(IOS_SDKS)}, not '{sdk}'")
    finished = run(["xcrun", "--sdk", sdk, "--show-sdk-version"], capture_output=True, text=True, check=False,
                   env={**env, **developer})
    if finished.returncode:
        raise SetupError(f"this Xcode has no {sdk} SDK: {finished.stderr.strip()}")
    print(f"{sdk} {finished.stdout.strip()}")
    return {"IOS_SDK": sdk, "IOS_DEPLOYMENT_TARGET": checked_target("ios-deployment-target", env.get("IOS_TARGET", "")),
            "IOS_TOOLCHAIN_FILE": env["TOOLCHAIN"]}


def variables(env, applications, run):
    """Everything to export."""
    found = {}
    if env.get("XCODE_VERSION"):
        found["DEVELOPER_DIR"] = developer_dir(env["XCODE_VERSION"], applications)
    chosen = dict(found)
    if env.get("MACOS_TARGET"):
        found["MACOSX_DEPLOYMENT_TARGET"] = checked_target("macos-deployment-target", env["MACOS_TARGET"])
    if env.get("IOS_SDK"):
        found.update(ios_variables(env, chosen, run))
    return found


def main(env=None, applications=APPLICATIONS, run=subprocess.run):
    """Export what the build reads; 1, with an error annotation, when something asked for isn't there."""
    env = dict(os.environ) if env is None else env
    try:
        found = variables(env, applications, run)
    except SetupError as error:
        print(f"::error::{error}")
        return 1
    with open(env["GITHUB_ENV"], "a", encoding="utf-8") as out:
        out.writelines(f"{name}={value}\n" for name, value in found.items())
    for name, value in found.items():
        print(f"{name}={value}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
