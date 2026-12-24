"""Package a native Android app, one with no Java of its own, as a signed APK.

On PATH as ci-apk after build-env (see build_env.py). For Linux runners set up by cpp-build's
android-abi, whose NDK, ABI and API level it packages for, with the runner's Android SDK.

Usage: ci-apk --manifest AndroidManifest.xml --lib LIB.so [--lib ...] --out APP.apk
              [--assets DIR] [--res DIR] [--target-api N] [--version-name X] [--version-code N]
              [--keystore FILE]

Each --lib goes in lib/<ABI>, with libc++_shared.so added when one needs it. What Android would
only show by refusing the app or killing it at launch fails here: a library for another ABI, not
aligned for 16 KB pages, or needing a library neither packaged nor the system's; a manifest without
android:hasCode="false", with a minSdkVersion below the API level built for, or whose
NativeActivity names a library that isn't packaged. --target-api picks the installed platform to
target, the newest by default.

The APK is signed by --keystore, whose password is APK_KEYSTORE_PASSWORD, or else by a new
throwaway key; Android then refuses it as an update to a copy signed by another.
"""

import argparse
import os
import re
import secrets
import subprocess
import sys
import tempfile
import xml.etree.ElementTree as ET
import zipfile
from pathlib import Path

ANDROID = "{http://schemas.android.com/apk/res/android}"
PAGE = 16 * 1024
STL = "libc++_shared.so"
# Each ABI's ELF machine, as llvm-readelf names it, and its directory in the NDK.
ABIS = {"arm64-v8a": ("AArch64", "aarch64-linux-android"),
        "armeabi-v7a": ("ARM", "arm-linux-androideabi"),
        "riscv64": ("RISC-V", "riscv64-linux-android"),
        "x86": ("Intel 80386", "i686-linux-android"),
        "x86_64": ("Advanced Micro Devices X86-64", "x86_64-linux-android")}


class ToolError(Exception):
    """A step that failed, with what to print."""


class Target:
    """The ABI, API level, NDK and SDK that cpp-build's android inputs exported."""

    def __init__(self, env):
        try:
            self.abi, self.api = env["ANDROID_ABI"], int(env["ANDROID_PLATFORM"].removeprefix("android-"))
            self.sdk, ndk = Path(env["ANDROID_HOME"]), Path(env["ANDROID_NDK_HOME"])
        except KeyError as error:
            raise ToolError(f"{error.args[0]} isn't set; cpp-build's android-abi sets it") from None
        self.machine, triple = ABIS[self.abi]
        self.llvm = newest((ndk / "toolchains" / "llvm" / "prebuilt").glob("*"), "NDK toolchain")
        self.libraries = self.llvm / "sysroot" / "usr" / "lib" / triple

    def system(self):
        """The libraries Android itself has at this API level."""
        return {path.name for path in (self.libraries / str(self.api)).glob("*.so")} - {"libc++.so"}


def numbers(path):
    """The numbers in a versioned directory's name, to compare by."""
    return [int(part) for part in re.findall(r"\d+", path.name)]


def newest(paths, what):
    """The highest-versioned of paths; ToolError when there is none."""
    found = sorted(paths, key=numbers)
    if not found:
        raise ToolError(f"no {what} is installed")
    return found[-1]


def parse_args(argv):
    """The command line."""
    parser = argparse.ArgumentParser(prog="ci-apk", description="Package a native Android app as a signed APK.")
    parser.add_argument("--manifest", required=True, type=Path, help="the AndroidManifest.xml to package")
    parser.add_argument("--lib", required=True, type=Path, action="append", help="a shared library to package")
    parser.add_argument("--out", required=True, type=Path, help="the .apk to write")
    parser.add_argument("--assets", type=Path, help="a directory to package as the app's assets")
    parser.add_argument("--res", type=Path, help="a resource directory, such as the launcher icon's")
    parser.add_argument("--target-api", type=int, help="the targetSdkVersion, unless the manifest has one")
    parser.add_argument("--version-name", help="the versionName, unless the manifest has one")
    parser.add_argument("--version-code", help="the versionCode, unless the manifest has one")
    parser.add_argument("--keystore", type=Path, help="a keystore to sign with; otherwise a throwaway key")
    return parser.parse_args(argv)


def tool(run, *command, env=None):
    """command's output, which it must exit 0 with; ToolError naming it otherwise."""
    command = [str(part) for part in command]
    try:
        result = run(command, capture_output=True, text=True, env=env, check=False)
    except FileNotFoundError:
        raise ToolError(f"{command[0]} isn't installed") from None
    if result.returncode != 0:
        raise ToolError(f"{Path(command[0]).name} failed ({result.returncode}):\n{result.stdout}{result.stderr}")
    return result.stdout


def reported(pattern, text, what):
    """What a pattern's group matches in a tool's output, or ToolError when the tool didn't say."""
    match = re.search(pattern, text, re.MULTILINE)
    if match is None:
        raise ToolError(f"no {what} in:\n{text}")
    return match.group(1).strip()


def library_problems(library, target, run):
    """What keeps one library from loading on target, and the names of the libraries it needs."""
    listing = tool(run, target.llvm / "bin" / "llvm-readelf", "-W", "-h", "-l", "-d", library)
    machine = reported(r"Machine:\s*(.*)", listing, "machine")
    if machine != target.machine:
        return [f"{library} is built for {machine}, not {target.abi}"], set()
    aligned = [int(align, 16) for align in re.findall(r"^\s*LOAD\s.*\s(0x[0-9a-f]+)$", listing, re.MULTILINE)]
    problems = []
    if "ELF64" in listing and min(aligned) < PAGE:
        problems.append(f"{library} is aligned for {min(aligned) // 1024} KB pages, not 16 KB: "
                        "link it with -Wl,-z,max-page-size=16384")
    return problems, set(re.findall(r"\(NEEDED\).*\[(.+)\]", listing))


def check_libraries(libraries, target, run):
    """The libraries to package, libc++_shared.so among them if needed; ToolError for one that won't load."""
    provided = target.system() | {library.name for library in libraries}
    problems, packaged = [], list(libraries)
    for library in libraries:
        found, needed = library_problems(library, target, run)
        missing = needed - provided
        if STL in missing:
            packaged.append(target.libraries / STL)
            provided.add(STL)
        problems += found + [f"{library} needs {name}, which is neither packaged nor in Android {target.api}"
                             for name in sorted(missing - {STL})]
    if problems:
        raise ToolError("\n".join(problems))
    return packaged


def check_manifest(manifest, names):
    """Fail unless the manifest is one for an app with no Java that starts a library in names."""
    try:
        application = ET.parse(manifest).getroot().find("application")
    except ET.ParseError as error:
        raise ToolError(f"{manifest} is not XML: {error}") from None
    if application is None or application.get(f"{ANDROID}hasCode") != "false":
        raise ToolError(f'{manifest}\'s <application> needs android:hasCode="false": the APK has no Java')
    for activity in application.iter("activity"):
        if activity.get(f"{ANDROID}name") != "android.app.NativeActivity":
            continue
        entries = {data.get(f"{ANDROID}name"): data.get(f"{ANDROID}value") for data in activity.iter("meta-data")}
        library = f"lib{entries.get('android.app.lib_name', 'main')}.so"
        if library not in names:
            raise ToolError(f"{manifest}'s NativeActivity loads {library}, which no --lib packages")


def platform(target, api):
    """The installed platform for api, or the newest released one."""
    wanted = re.compile(rf"android-{api or '[0-9]+'}(\.\d+)?")
    platforms = [path for path in (target.sdk / "platforms").glob("*") if wanted.fullmatch(path.name)]
    return newest(platforms, f"Android platform {api or ''}".strip())


def link(args, target, tools, work, run):
    """The unsigned APK of the manifest, resources and assets, without the libraries."""
    base, chosen = work / "base.apk", platform(target, args.target_api)
    command = [tools / "aapt2", "link", "-o", base, "-I", chosen / "android.jar", "--manifest", args.manifest,
               "--min-sdk-version", target.api, "--target-sdk-version", numbers(chosen)[0]]
    for option, value in (("-A", args.assets), ("--version-name", args.version_name),
                          ("--version-code", args.version_code)):
        if value:
            command += [option, value]
    if args.res:
        tool(run, tools / "aapt2", "compile", "--dir", args.res, "-o", work / "res.zip")
        command.append(work / "res.zip")
    tool(run, *command)
    badging = tool(run, tools / "aapt2", "dump", "badging", base)
    # aapt2 before 36 calls it sdkVersion, and 36 minSdkVersion.
    minimum = int(reported(r"^(?:sdkVersion|minSdkVersion):'(\d+)'", badging, "minSdkVersion"))
    if minimum < target.api:
        raise ToolError(f"{args.manifest}'s minSdkVersion is {minimum}, but the libraries need {target.api}")
    return base


def keystore(args, work, run, env):
    """The keystore to sign with, and the environment holding its password."""
    if args.keystore:
        if not env.get("APK_KEYSTORE_PASSWORD"):
            raise ToolError("--keystore needs its password in APK_KEYSTORE_PASSWORD")
        return args.keystore, env
    store, env = work / "throwaway.jks", {**env, "APK_KEYSTORE_PASSWORD": secrets.token_urlsafe(24)}
    tool(run, "keytool", "-genkeypair", "-keystore", store, "-storepass:env", "APK_KEYSTORE_PASSWORD",
         "-alias", "ci-apk", "-keyalg", "RSA", "-keysize", "2048", "-validity", "10000",
         "-dname", "CN=ci-apk throwaway key", env=env)
    return store, env


def package(args, run, env, work):
    """Check, link, align and sign; the line that says what was made."""
    target = Target(env)
    tools = newest((target.sdk / "build-tools").glob("*"), "Android build-tools")
    libraries = check_libraries(args.lib, target, run)
    check_manifest(args.manifest, {library.name for library in libraries})
    base = link(args, target, tools, work, run)
    # Stored, not deflated: Android maps the libraries straight from the APK.
    with zipfile.ZipFile(base, "a", zipfile.ZIP_STORED) as apk:
        for library in libraries:
            apk.write(library, f"lib/{target.abi}/{library.name}")
    args.out.parent.mkdir(parents=True, exist_ok=True)
    tool(run, tools / "zipalign", "-f", "-P", "16", "4", base, args.out)
    store, signing = keystore(args, work, run, env)
    tool(run, tools / "apksigner", "sign", "--ks", store, "--ks-pass", "env:APK_KEYSTORE_PASSWORD", args.out,
         env=signing)
    tool(run, tools / "apksigner", "verify", args.out)
    return f"Package: {args.out} ({target.abi}, API {target.api}): {', '.join(lib.name for lib in libraries)}"


def main(argv=None, run=subprocess.run, env=None):
    """Make the package; 1, with an error annotation, when a step fails."""
    args = parse_args(sys.argv[1:] if argv is None else argv)
    env = dict(os.environ) if env is None else env
    try:
        with tempfile.TemporaryDirectory() as work:
            print(package(args, run, env, Path(work)))
    except ToolError as error:
        # An annotation is one line, so each newline is escaped.
        print("::error::ci-apk: " + str(error).replace("\n", "%0A"))
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
