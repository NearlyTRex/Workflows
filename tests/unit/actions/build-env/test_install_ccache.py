"""install_ccache.py, with ccache's release downloads stood in for by archives built here."""

import hashlib
import io
import json
import runpy
import sys
import zipfile

import pytest

from script_helpers import ROOT, load_script

install_ccache = load_script("actions/build-env/install_ccache.py")


def release_zip(files):
    """A .zip holding files, as {name: bytes}."""
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as archive:
        for name, data in files.items():
            archive.writestr(name, data)
    return buffer.getvalue()


def pinned(tmp_path, monkeypatch, data):
    """Pin ccache 5.0 with data's own sha256 for each machine, so a test archive passes the check."""
    digest = hashlib.sha256(data).hexdigest()
    path = tmp_path / "pins.json"
    path.write_text(json.dumps({"ccache": {"version": "5.0", "sha256": {"X64": digest, "ARM64": digest}}}))
    monkeypatch.setattr(install_ccache, "PINS", path)


def release_url(machine):
    return f"https://github.com/ccache/ccache/releases/download/v5.0/ccache-5.0-windows-{machine}.zip"


def run(tmp_path, downloads, arch="X64"):
    env = {"RUNNER_ARCH": arch, "RUNNER_TEMP": str(tmp_path / "temp"), "GITHUB_PATH": str(tmp_path / "github_path")}
    requested = []

    def download(url):
        requested.append(url)
        return downloads[url]

    return install_ccache.main(env, download=download), requested


@pytest.mark.parametrize("arch, machine", [("X64", "x86_64"), ("ARM64", "aarch64")])
def test_unpacks_the_checked_archive_and_puts_ccache_on_path(tmp_path, capsys, monkeypatch, arch, machine):
    folder = f"ccache-5.0-windows-{machine}"
    data = release_zip({f"{folder}/ccache.exe": b"MZ", f"{folder}/MANUAL.md": b"# ccache"})
    pinned(tmp_path, monkeypatch, data)
    status, requested = run(tmp_path, {release_url(machine): data}, arch=arch)
    bin_dir = tmp_path / "temp" / "ccache-install" / folder
    assert status == 0 and requested == [release_url(machine)]
    assert (bin_dir / "ccache.exe").read_bytes() == b"MZ"
    assert (tmp_path / "github_path").read_text(encoding="utf-8") == f"{bin_dir}\n"
    assert capsys.readouterr().out == f"ccache 5.0 in {bin_dir}\n"


def test_an_archive_that_does_not_match_its_pin_is_refused(tmp_path, capsys, monkeypatch):
    pinned(tmp_path, monkeypatch, b"the archive pinned")
    status, _ = run(tmp_path, {release_url("x86_64"): release_zip({"ccache/ccache.exe": b"MZ"})})
    assert status == 1
    assert capsys.readouterr().out == f"::error::{release_url('x86_64')} does not match its pinned sha256\n"
    assert not (tmp_path / "github_path").exists()


@pytest.mark.parametrize("files", [
    {"ccache.exe": b"MZ"},                                     # not in a folder
    {"a/ccache.exe": b"MZ", "b/ccache.exe": b"MZ"},            # two of them
    {"ccache/README.md": b"#"},                                # none
])
def test_an_archive_without_one_ccache_in_a_folder_is_refused(tmp_path, capsys, monkeypatch, files):
    data = release_zip(files)
    pinned(tmp_path, monkeypatch, data)
    status, _ = run(tmp_path, {release_url("x86_64"): data})
    assert status == 1
    assert capsys.readouterr().out == f"::error::{release_url('x86_64')} does not hold one ccache.exe in a folder\n"
    assert not (tmp_path / "github_path").exists()


@pytest.mark.parametrize("arch, named", [("X86", "X86"), ("", "this machine")])
def test_refuses_a_machine_it_has_no_build_for(tmp_path, capsys, arch, named):
    status, requested = run(tmp_path, {}, arch=arch)
    assert status == 1 and requested == []
    assert capsys.readouterr().out == f"::error::ccache publishes no Windows build for {named}\n"


def test_reads_the_environment_when_run_as_a_script(monkeypatch, capsys):
    monkeypatch.setenv("RUNNER_ARCH", "X86")
    monkeypatch.setattr(sys, "argv", ["install_ccache.py"])
    with pytest.raises(SystemExit) as exit_info:
        runpy.run_path(str(ROOT / "actions" / "build-env" / "install_ccache.py"), run_name="__main__")
    assert exit_info.value.code == 1
    assert "no Windows build for X86" in capsys.readouterr().out
