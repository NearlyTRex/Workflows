"""setup_msvc.py, with stand-ins for vswhere and vcvarsall."""

import subprocess

import pytest

from script_helpers import load_script, written

msvc = load_script("actions/msvc/setup_msvc.py")

STUDIO = r"C:\Program Files\Microsoft Visual Studio\2022\Enterprise"
STORE = r"C:\VC\lib\x64\store;C:\VC\lib\x64"


@pytest.fixture
def setup(tmp_path):
    """A function that runs main where vswhere and vcvarsall answer as given: (status, exports, commands)."""
    def run_main(found=f"{STUDIO}\r\nC:\\Older\r\n", printed="", vswhere=0, vcvars=0, **env):
        commands = []

        def run(command, *, capture_output, text, **_):
            assert capture_output and text
            commands.append(command)
            asked = isinstance(command, list)
            return subprocess.CompletedProcess(command, vswhere if asked else vcvars, found if asked else printed, "went wrong")
        out = tmp_path / "env"
        out.touch()
        status = msvc.main({"GITHUB_ENV": str(out), "PROGRAMFILES(X86)": "x", **env}, run)
        return status, written(out), commands
    return run_main


def test_what_the_command_prompt_sets_or_changes_is_exported(setup, capsys):
    printed = "Path=C:\\VC\\bin;C:\\Windows\nINCLUDE=C:\\VC\\include\nOS=Windows_NT\nEQ=a=b\n=C:=C:\\work\nnoise\n"
    status, exported, commands = setup(printed=printed, PATH="C:\\Windows", OS="Windows_NT", MSVC_ARCH="x64_arm64")

    assert status == 0
    assert exported == {"Path": "C:\\VC\\bin;C:\\Windows", "INCLUDE": "C:\\VC\\include", "EQ": "a=b"}
    assert commands[0][1:] == ["-latest", "-products", "*", "-requires", msvc.COMPONENT, "-property", "installationPath"]
    assert commands[0][0].endswith(r"Microsoft Visual Studio\Installer\vswhere.exe")
    assert commands[1] == rf'cmd /s /c ""{STUDIO}\VC\Auxiliary\Build\vcvarsall.bat" x64_arm64 > nul && set"'
    assert capsys.readouterr().out == f"MSVC environment from {STUDIO} (x64_arm64): 3 variables\n"


@pytest.mark.parametrize("given, link", [("", "WindowsApp.lib"), ("LINK=/DEBUG\n", "WindowsApp.lib /DEBUG")])
def test_uwp_links_the_store_libraries(setup, capsys, given, link):
    status, exported, commands = setup(printed=f"LIB={STORE}\n{given}", MSVC_UWP="true")

    assert status == 0
    assert exported == {"LIB": STORE, "LINK": link}
    assert "x64 uwp > nul" in commands[1]
    assert "(x64 uwp)" in capsys.readouterr().out


@pytest.mark.parametrize("options, problem", [
    ({"vswhere": 1}, "no Visual Studio with the C++ tools found"),
    ({"found": "\r\n"}, "no Visual Studio with the C++ tools found"),
    ({"vcvars": 1, "printed": "[ERROR]"}, "vcvarsall failed for x64:%0A[ERROR]went wrong"),
    ({"MSVC_UWP": "true", "printed": "LIB=C:\\restore\\lib\n"}, "vcvarsall's uwp mode found no store libraries for x64"),
    ({"MSVC_UWP": "true"}, "vcvarsall's uwp mode found no store libraries for x64"),
    ({"MSVC_ARCH": "x64 & del"}, "msvc-arch must be a vcvarsall architecture, such as x64, not 'x64 & del'"),
])
def test_an_environment_that_cannot_be_set_up_fails(setup, capsys, options, problem):
    status, exported, _ = setup(**options)

    assert (status, exported) == (1, {})
    assert capsys.readouterr().out == f"::error::{problem}\n"
