"""Export a Visual Studio Developer Command Prompt's environment to the job's later steps.

Reads MSVC_ARCH, a vcvarsall architecture, and MSVC_UWP from the environment. Visual Studio is
found with vswhere rather than by a path that names an edition, and what vcvarsall sets or
changes goes to $GITHUB_ENV.

For UWP, the store libraries must be there for this toolset, or every link would quietly pick
the desktop CRT. The store CRT's startup calls RoInitialize, so LINK, which link.exe reads
before its command line, adds WindowsApp.lib to every link, a build system's compiler checks
included, ahead of the desktop libraries they name.
"""

import os
import re
import subprocess
import sys
from pathlib import PureWindowsPath

COMPONENT = "Microsoft.VisualStudio.Component.VC.Tools.x86.x64"
# What vcvarsall takes, less anything cmd would read as more than an argument
ARCHITECTURE = re.compile(r"\w+")


class SetupError(Exception):
    """An environment that can't be set up, with what to print."""


def visual_studio(env, run):
    """Where the newest Visual Studio with the C++ tools is installed."""
    vswhere = PureWindowsPath(env.get("ProgramFiles(x86)", r"C:\Program Files (x86)"), "Microsoft Visual Studio",
                              "Installer", "vswhere.exe")
    finished = run([str(vswhere), "-latest", "-products", "*", "-requires", COMPONENT, "-property", "installationPath"],
                   capture_output=True, text=True, check=False)
    lines = finished.stdout.split("\n")
    if finished.returncode or not lines[0].strip():
        raise SetupError("no Visual Studio with the C++ tools found")
    return PureWindowsPath(lines[0].strip())


def command_prompt(studio, arch, uwp, run):
    """Every variable a Developer Command Prompt for arch has, by name."""
    vcvars = studio / "VC" / "Auxiliary" / "Build" / "vcvarsall.bat"
    mode = " uwp" if uwp else ""
    # One string, as cmd's quoting isn't what a list would be turned into; /s takes off the outer quotes
    finished = run(f'cmd /s /c ""{vcvars}" {arch}{mode} > nul && set"', capture_output=True, text=True, errors="replace",
                   check=False)
    if finished.returncode:
        raise SetupError(f"vcvarsall failed for {arch}{mode}:\n{finished.stdout}{finished.stderr}")
    # cmd keeps each drive's folder in a variable whose name starts with =, which set lists too
    return dict(line.split("=", 1) for line in finished.stdout.splitlines() if line.find("=") > 0)


def link_store_libraries(variables, arch):
    """Add WindowsApp.lib to every link, when vcvarsall found the store libraries."""
    directories = [PureWindowsPath(directory) for directory in variables.get("LIB", "").split(";")]
    if not any("store" in directory.parts for directory in directories):
        raise SetupError(f"vcvarsall's uwp mode found no store libraries for {arch}")
    variables["LINK"] = f"WindowsApp.lib {variables.get('LINK', '')}".strip()


def main(env=None, run=subprocess.run):
    """Export what the command prompt sets or changes; 1, with an error annotation, when it can't be set up."""
    env = os.environ if env is None else env
    arch, uwp = env.get("MSVC_ARCH", "x64"), env.get("MSVC_UWP") == "true"
    try:
        if not ARCHITECTURE.fullmatch(arch):
            raise SetupError(f"msvc-arch must be a vcvarsall architecture, such as x64, not '{arch}'")
        studio = visual_studio(env, run)
        variables = command_prompt(studio, arch, uwp, run)
        if uwp:
            link_store_libraries(variables, arch)
    except SetupError as error:
        print("::error::" + str(error).replace("\n", "%0A"))
        return 1
    # Windows ignores the case of a name, and Python upper-cases the ones it reads
    before = {name.upper(): value for name, value in env.items()}
    changed = {name: value for name, value in variables.items() if before.get(name.upper()) != value}
    with open(env["GITHUB_ENV"], "a", encoding="utf-8") as out:
        out.writelines(f"{name}={value}\n" for name, value in changed.items())
    print(f"MSVC environment from {studio} ({arch}{' uwp' if uwp else ''}): {len(changed)} variables")
    return 0


if __name__ == "__main__":
    sys.exit(main())
