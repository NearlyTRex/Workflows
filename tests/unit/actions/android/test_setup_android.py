"""setup_android.py, over an SDK laid out as the runner's and an sdkmanager stood in for."""

import json
import subprocess

import pytest

from script_helpers import load_script

setup_android = load_script("actions/android/setup_android.py")

ABIS = {"arm64-v8a": {"min_os_version": 21}, "riscv64": {"min_os_version": 35}, "x86": {}}


def add_ndk(sdk, version):
    """An NDK in sdk with only the metadata that is read."""
    meta = sdk / "ndk" / version / "meta"
    meta.mkdir(parents=True)
    (meta / "abis.json").write_text(json.dumps(ABIS), encoding="utf-8")
    (meta / "platforms.json").write_text(json.dumps({"min": 21, "max": 35}), encoding="utf-8")


@pytest.fixture(name="sdk")
def fixture_sdk(tmp_path):
    root = tmp_path / "sdk"
    for version in ("27.3.13750724", "27.10.1", "29.0.14206865"):
        add_ndk(root, version)
    (root / "ndk" / "side-by-side").mkdir()
    return root


def run_main(sdk, run=None, **env):
    """main() for the SDK; its status and the variables it exported."""
    out = sdk.parent / "github_env"
    out.touch()
    env = {"ANDROID_HOME": str(sdk), "ABI": "arm64-v8a", "API": "24", "TOOLCHAIN": "/t.cmake",
           "GITHUB_ENV": str(out), **env}
    status = setup_android.main(env, run)
    return status, dict(line.split("=", 1) for line in out.read_text(encoding="utf-8").splitlines())


def test_exports_the_newest_installed_release_of_a_major(sdk, capsys):
    status, exported = run_main(sdk, NDK_VERSION="27")
    ndk = str(sdk / "ndk" / "27.10.1")
    assert status == 0
    assert exported == {"ANDROID_NDK_HOME": ndk, "ANDROID_NDK_ROOT": ndk, "ANDROID_NDK": ndk,
                        "ANDROID_ABI": "arm64-v8a", "ANDROID_PLATFORM": "android-24",
                        "ANDROID_TOOLCHAIN_FILE": "/t.cmake"}
    assert capsys.readouterr().out == "NDK 27.10.1 for arm64-v8a, API level 24 and newer\n"


def test_no_version_is_the_runners_default(sdk):
    status, exported = run_main(sdk, ANDROID_NDK_HOME=str(sdk / "ndk" / "29.0.14206865"))
    assert status == 0
    assert exported["ANDROID_NDK_HOME"].endswith("29.0.14206865")


@pytest.mark.parametrize("api", ["21", "35"])
def test_the_oldest_and_newest_api_levels_will_do(sdk, api):
    status, exported = run_main(sdk, NDK_VERSION="29", API=api)
    assert (status, exported["ANDROID_PLATFORM"]) == (0, f"android-{api}")


def test_a_whole_version_already_installed_is_used_as_it_is(sdk):
    status, exported = run_main(sdk, NDK_VERSION="27.3.13750724")
    assert status == 0
    assert exported["ANDROID_NDK_HOME"].endswith("27.3.13750724")


def test_a_missing_whole_version_is_installed_by_sdkmanager(sdk):
    commands = []

    def sdkmanager(command, **options):
        assert options["input"] == "y\n"
        commands.append(command)
        add_ndk(sdk, "28.2.13676358")
        return subprocess.CompletedProcess(command, 0)

    status, exported = run_main(sdk, sdkmanager, NDK_VERSION="28.2.13676358")
    assert status == 0
    assert exported["ANDROID_NDK_HOME"].endswith("28.2.13676358")
    assert commands == [[str(sdk / "cmdline-tools" / "latest" / "bin" / "sdkmanager"), "--install",
                         "ndk;28.2.13676358"]]


@pytest.mark.parametrize("returncode", [0, 1])
def test_an_install_that_leaves_no_ndk_fails(sdk, capsys, returncode):
    status, exported = run_main(sdk, lambda command, **_: subprocess.CompletedProcess(command, returncode),
                                NDK_VERSION="28.0.1")
    assert (status, exported) == (1, {})
    assert capsys.readouterr().out == "::error::sdkmanager could not install ndk;28.0.1\n"


@pytest.mark.parametrize("env, message", [
    ({"ANDROID_HOME": ""}, "ANDROID_HOME is not set"),
    ({}, "the runner names no default NDK"),
    ({"NDK_VERSION": "26"}, "no NDK 26 is installed, only 27.3.13750724, 27.10.1, 29.0.14206865;"),
    ({"NDK_VERSION": "29", "ABI": "arm64"}, "android-abi must be one of arm64-v8a, riscv64, x86, not 'arm64'"),
    ({"NDK_VERSION": "29", "API": "19"}, "android-api must be 21 to 35 for arm64-v8a with NDK 29.0.14206865"),
    ({"NDK_VERSION": "29", "API": "36"}, "android-api must be 21 to 35"),
    ({"NDK_VERSION": "29", "API": "24", "ABI": "riscv64"}, "android-api must be 35 to 35 for riscv64"),
    ({"NDK_VERSION": "29", "API": "android-24", "ABI": "x86"}, "for x86 with NDK 29.0.14206865, not 'android-24'"),
])
def test_a_target_the_ndk_cannot_build_for_fails(sdk, capsys, env, message):
    status, exported = run_main(sdk, **env)
    assert (status, exported) == (1, {})
    printed = capsys.readouterr().out
    assert printed.startswith("::error::") and message in printed


def test_an_sdk_without_any_ndk_says_so(tmp_path, capsys):
    (tmp_path / "sdk").mkdir()
    assert run_main(tmp_path / "sdk", NDK_VERSION="27")[0] == 1
    assert "is installed, only none;" in capsys.readouterr().out
