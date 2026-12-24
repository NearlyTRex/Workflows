"""setup_apple.py, with a folder of Xcodes and a stand-in for xcrun."""

import subprocess

import pytest

from script_helpers import load_script, written

apple = load_script("actions/apple/setup_apple.py")


@pytest.fixture
def setup(tmp_path):
    """A function that runs main with Xcodes 26.2 and 26.3 installed: (status, exports, xcrun's calls)."""
    for version in ("26.3", "26.2"):
        (tmp_path / f"Xcode_{version}.app" / "Contents" / "Developer").mkdir(parents=True)

    def run_main(xcrun=0, applications=tmp_path, **env):
        calls = []

        def run(command, *, env, capture_output, text, **_):
            assert capture_output and text
            calls.append((command, env.get("DEVELOPER_DIR")))
            return subprocess.CompletedProcess(command, xcrun, "26.2\n", "no such SDK\n")
        out = tmp_path / "env"
        out.touch()
        status = apple.main({"GITHUB_ENV": str(out), "TOOLCHAIN": "ios.cmake", **env}, applications, run)
        return status, written(out), calls
    return run_main


def test_nothing_asked_for_changes_nothing(setup):
    assert setup(XCODE_VERSION="", MACOS_TARGET="", IOS_SDK="", IOS_TARGET="15.0") == (0, {}, [])


def test_macos_gets_its_xcode_and_deployment_target(setup, tmp_path, capsys):
    status, exported, calls = setup(XCODE_VERSION="26.3", MACOS_TARGET="11.0")

    assert (status, calls) == (0, [])
    assert exported == {"DEVELOPER_DIR": str(tmp_path / "Xcode_26.3.app/Contents/Developer"), "MACOSX_DEPLOYMENT_TARGET": "11.0"}
    assert "MACOSX_DEPLOYMENT_TARGET=11.0\n" in capsys.readouterr().out


def test_ios_gets_its_sdk_from_the_chosen_xcode(setup, tmp_path, capsys):
    status, exported, calls = setup(XCODE_VERSION="26.2", IOS_SDK="iphonesimulator", IOS_TARGET="15.0")
    developer = str(tmp_path / "Xcode_26.2.app/Contents/Developer")

    assert status == 0
    assert exported == {"DEVELOPER_DIR": developer, "IOS_SDK": "iphonesimulator", "IOS_DEPLOYMENT_TARGET": "15.0", "IOS_TOOLCHAIN_FILE": "ios.cmake"}
    assert calls == [(["xcrun", "--sdk", "iphonesimulator", "--show-sdk-version"], developer)]
    assert capsys.readouterr().out.startswith("iphonesimulator 26.2\n")


@pytest.mark.parametrize("env, problem", [
    ({"XCODE_VERSION": "9.9"}, "no Xcode 9.9 on this image, only 26.2, 26.3"),
    ({"MACOS_TARGET": "11.0 -x"}, "macos-deployment-target must be a version, such as 15.0, not '11.0 -x'"),
    ({"IOS_SDK": "watchos"}, "ios-sdk must be iphoneos or iphonesimulator, not 'watchos'"),
    ({"IOS_SDK": "iphoneos", "xcrun": 1}, "this Xcode has no iphoneos SDK: no such SDK"),
    ({"IOS_SDK": "iphoneos"}, "ios-deployment-target must be a version, such as 15.0, not ''"),
])
def test_what_is_not_there_fails(setup, capsys, env, problem):
    status, exported, _ = setup(**env)

    assert (status, exported) == (1, {})
    assert capsys.readouterr().out.splitlines()[-1] == f"::error::{problem}"


def test_an_image_without_a_named_xcode_says_so(setup, tmp_path, capsys):
    assert setup(applications=tmp_path / "gone", XCODE_VERSION="1")[0] == 1
    assert "only none" in capsys.readouterr().out
