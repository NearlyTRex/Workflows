"""build_image.py: the image each of cpp-build's inputs names."""

import pytest

from script_helpers import load_script

build_image = load_script("actions/build-image/build_image.py")


@pytest.mark.parametrize("env, image", [
    ({"DEVKITPRO_PLATFORM": "switch", "CLASSIC_MAC": "false"}, "devkitpro/devkita64:"),
    ({"LINUX_IMAGE": "ubuntu-22.04"}, "buildpack-deps:jammy-scm@sha256:"),
    ({"CLASSIC_MAC": "true"}, "ghcr.io/autc04/retro68:latest@sha256:"),
    ({"CONTAINER": "debian:12"}, "debian:12"),
])
def test_an_input_picks_its_pinned_image(tmp_path, capsys, env, image):
    output = tmp_path / "output"
    assert build_image.main({"GITHUB_OUTPUT": str(output), **env}) == 0
    assert output.read_text().startswith(f"image={image}")
    assert f"Building in {image}" in capsys.readouterr().out


def test_no_input_picks_no_image(tmp_path, capsys):
    output = tmp_path / "output"
    assert build_image.main({"GITHUB_OUTPUT": str(output)}) == 0
    assert output.read_text() == "image=\n"
    assert capsys.readouterr().out == "Building in the runner itself\n"


@pytest.mark.parametrize("env, problem", [
    ({"DEVKITPRO_PLATFORM": "swich"}, "devkitpro must be switch, not 'swich'"),
    ({"LINUX_IMAGE": "ubuntu-20.04"}, "linux-image must be ubuntu-22.04, not 'ubuntu-20.04'"),
    ({"CONTAINER": "debian:12", "DEVKITPRO_PLATFORM": "switch"},
     "container and devkitpro each pick the job's image, so only one can be given"),
    ({"LINUX_IMAGE": "ubuntu-22.04", "CLASSIC_MAC": "true"},
     "linux-image and classic-mac each pick the job's image, so only one can be given"),
])
def test_an_input_that_picks_no_one_image_fails(tmp_path, capsys, env, problem):
    output = tmp_path / "output"
    assert build_image.main({"GITHUB_OUTPUT": str(output), **env}) == 1
    assert capsys.readouterr().out == f"::error::{problem}\n"
    assert not output.exists()
