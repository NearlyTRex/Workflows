"""check_build_target.py: which inputs name a target, and what a classic Mac build is given."""

import pytest

from script_helpers import load_script, written

target = load_script("actions/build-target/check_build_target.py")


@pytest.mark.parametrize("env, problem", [
    ({"DEVKITPRO_PLATFORM": "swich"}, "devkitpro must be switch, not 'swich'"),
    ({"LINUX_IMAGE": "ubuntu-20.04"}, "linux-image must be ubuntu-22.04, not 'ubuntu-20.04'"),
    ({"CONTAINER": "debian:12", "DEVKITPRO_PLATFORM": "switch"}, "container and devkitpro each pick the job's image, so only one can be given"),
    ({"LINUX_IMAGE": "ubuntu-22.04", "CLASSIC_MAC": "true"}, "linux-image and classic-mac each pick the job's image, so only one can be given"),
    ({"ANDROID_ABI": "arm64-v8a", "RUNNER_OS": "macOS"}, "android-abi needs a Linux runner, not macOS"),
    ({"IOS_SDK": "iphoneos"}, "ios-sdk needs a macOS runner, not Linux"),
])
def test_a_target_the_job_cannot_build_for_fails(tmp_path, capsys, env, problem):
    assert target.main({"RUNNER_OS": "Linux", "GITHUB_ENV": str(tmp_path / "env"), **env}) == 1
    assert capsys.readouterr().out == f"::error::{problem}\n"
    assert not (tmp_path / "env").exists()


@pytest.mark.parametrize("env", [
    {}, {"CONTAINER": "debian:12", "DEVKITPRO_PLATFORM": "", "CLASSIC_MAC": "false"}, {"DEVKITPRO_PLATFORM": "switch"},
    {"LINUX_IMAGE": "ubuntu-22.04"}, {"ANDROID_ABI": "x86_64"}, {"IOS_SDK": "iphoneos", "RUNNER_OS": "macOS"},
])
def test_one_target_the_job_can_build_for_passes(tmp_path, capsys, env):
    assert target.main({"RUNNER_OS": "Linux", "GITHUB_ENV": str(tmp_path / "env"), **env}) == 0
    assert capsys.readouterr().out == ""
    assert not (tmp_path / "env").exists()


def test_classic_mac_gets_each_toolchain_file(tmp_path):
    assert target.main({"RUNNER_OS": "Linux", "GITHUB_ENV": str(tmp_path / "env"), "CLASSIC_MAC": "true"}) == 0
    assert written(tmp_path / "env") == {
        "RETRO68_68K_TOOLCHAIN_FILE": "/Retro68-build/toolchain/m68k-apple-macos/cmake/retro68.toolchain.cmake",
        "RETRO68_PPC_TOOLCHAIN_FILE": "/Retro68-build/toolchain/powerpc-apple-macos/cmake/retroppc.toolchain.cmake",
        "RETRO68_CARBON_TOOLCHAIN_FILE": "/Retro68-build/toolchain/powerpc-apple-macos/cmake/retrocarbon.toolchain.cmake"}
