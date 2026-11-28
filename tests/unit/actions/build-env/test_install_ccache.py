"""install_ccache.py, with ccache's release downloads stood in for by archives built here."""

import hashlib
import io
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


def pinned(monkeypatch, arch, data):
    """Pin arch's release to data's own sha256, so a test archive passes the check."""
    release = install_ccache.RELEASES[arch]
    monkeypatch.setitem(install_ccache.RELEASES, arch, release._replace(sha256=hashlib.sha256(data).hexdigest()))
    return release.url


def run(tmp_path, downloads, arch="X64"):
    env = {"RUNNER_ARCH": arch, "RUNNER_TEMP": str(tmp_path / "temp"), "GITHUB_PATH": str(tmp_path / "github_path")}
    requested = []

    def download(url):
        requested.append(url)
        return downloads[url]

    return install_ccache.main(env, download=download), requested


@pytest.mark.parametrize("arch, folder", [
    ("X64", "ccache-4.14.3-windows-x86_64"),
    ("ARM64", "ccache-4.14.3-windows-aarch64"),
])
def test_unpacks_the_checked_archive_and_puts_ccache_on_path(tmp_path, capsys, monkeypatch, arch, folder):
    data = release_zip({f"{folder}/ccache.exe": b"MZ", f"{folder}/MANUAL.md": b"# ccache"})
    url = pinned(monkeypatch, arch, data)
    status, requested = run(tmp_path, {url: data}, arch=arch)
    bin_dir = tmp_path / "temp" / "ccache-install" / folder
    assert status == 0
    assert requested == [url] and url.endswith(f"/v4.14.3/{folder}.zip")
    assert (bin_dir / "ccache.exe").read_bytes() == b"MZ"
    assert (tmp_path / "github_path").read_text(encoding="utf-8") == f"{bin_dir}\n"
    assert capsys.readouterr().out == f"ccache 4.14.3 in {bin_dir}\n"


def test_pins_the_digests_github_lists():
    assert install_ccache.RELEASES["X64"].sha256 == "c845c3d65be81954c75659145a522a793a27586bf940c5dcfe18af33fa1a67dd"
    assert install_ccache.RELEASES["ARM64"].sha256 == "4c12ee652936c83b7730ff16f93c86e9e905a91aed9549ce1304185f33c8b3e4"


def test_an_archive_that_does_not_match_its_pin_is_refused(tmp_path, capsys):
    url = install_ccache.RELEASES["X64"].url
    status, _ = run(tmp_path, {url: release_zip({"ccache/ccache.exe": b"MZ"})})
    assert status == 1
    assert capsys.readouterr().out == f"::error::{url} does not match its pinned sha256\n"
    assert not (tmp_path / "github_path").exists()


@pytest.mark.parametrize("files", [
    {"ccache.exe": b"MZ"},                                     # not in a folder
    {"a/ccache.exe": b"MZ", "b/ccache.exe": b"MZ"},            # two of them
    {"ccache/README.md": b"#"},                                # none
])
def test_an_archive_without_one_ccache_in_a_folder_is_refused(tmp_path, capsys, monkeypatch, files):
    data = release_zip(files)
    url = pinned(monkeypatch, "X64", data)
    status, _ = run(tmp_path, {url: data})
    assert status == 1
    assert capsys.readouterr().out == f"::error::{url} does not hold one ccache.exe in a folder\n"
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


def test_fetch_reads_the_whole_response(monkeypatch):
    class Response:
        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

        def read(self):
            return b"archive"

    opened = []

    def urlopen(url, timeout):
        opened.append((url, timeout))
        return Response()

    monkeypatch.setattr(install_ccache.urllib.request, "urlopen", urlopen)
    assert install_ccache.fetch("https://example.invalid/x.zip") == b"archive"
    assert opened == [("https://example.invalid/x.zip", 300)]
