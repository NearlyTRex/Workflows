"""Install Inno Setup from Chocolatey, and compile an installer script with it.

Reads INNO_VERSION, INSTALLER (the .iss script), VERSION and DEFINE, the preprocessor name the
script reads the version from. The Chocolatey community feed sometimes rate-limits or times out,
which says nothing about the installer being built, so the install gets a few tries.
"""

import os
import subprocess
import sys
import time
from pathlib import Path

TRIES = 3
WAIT = 30


def install(version, run, sleep):
    """Whether Chocolatey installed the version, waiting longer after each failure."""
    for attempt in range(1, TRIES + 1):
        if run(["choco", "install", "innosetup", "--version", version, "--no-progress", "-y"], check=False).returncode == 0:
            return True
        if attempt < TRIES:
            print(f"::warning::Installing Inno Setup failed (attempt {attempt} of {TRIES}); retrying in {WAIT * attempt}s",
                  flush=True)
            sleep(WAIT * attempt)
    return False


def main(env=None, run=subprocess.run, sleep=time.sleep):
    """Install and compile; 1, with an error annotation, when either fails."""
    env = os.environ if env is None else env
    if not install(env["INNO_VERSION"], run, sleep):
        print(f"::error::Could not install Inno Setup {env['INNO_VERSION']} from Chocolatey")
        return 1
    compilers = sorted(Path(env.get("ProgramFiles(x86)", r"C:\Program Files (x86)")).glob("Inno Setup */ISCC.exe"))
    if not compilers:
        print("::error::ISCC.exe not found after installing Inno Setup")
        return 1
    status = run([str(compilers[0]), f"/D{env['DEFINE']}={env['VERSION']}", env["INSTALLER"]], check=False).returncode
    if status:
        print(f"::error file={env['INSTALLER']}::Inno Setup failed with exit code {status}")
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
