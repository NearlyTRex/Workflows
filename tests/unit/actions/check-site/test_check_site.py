"""check_site.py, over site directories written here."""

import runpy
import sys

import pytest

from script_helpers import ROOT, load_script

check_site = load_script("actions/check-site/check_site.py")


def write_site(directory, files):
    """A site at directory holding files, {relative path: text}."""
    for name, text in files.items():
        path = directory / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
    return directory


def test_counts_files_in_subdirectories(tmp_path):
    site = write_site(tmp_path, {"index.html": "12345", "lib/sort.js": "123"})
    assert check_site.site_size(site) == (2, 8)


def test_a_site_with_an_index_passes(tmp_path, capsys):
    site = write_site(tmp_path / "_site", {"index.html": "<html></html>"})
    assert check_site.main([str(site)]) == 0
    assert capsys.readouterr().out == f"{site}: 1 files, 13 bytes\n"


def test_a_missing_directory_fails(tmp_path, capsys):
    assert check_site.main([str(tmp_path / "_site")]) == 1
    assert capsys.readouterr().out == (
        f"::error::{tmp_path}/_site is not a directory; did the build write the site somewhere else?\n")


def test_a_site_without_an_index_fails(tmp_path, capsys):
    site = write_site(tmp_path, {"Sony.html": "<html></html>"})
    assert check_site.main([str(site)]) == 1
    assert capsys.readouterr().out == f"::error::{site} has no index.html, so the site's root would answer 404\n"


def test_a_site_over_the_limit_fails(tmp_path, monkeypatch):
    site = write_site(tmp_path, {"index.html": "12345"})
    monkeypatch.setattr(check_site, "LIMIT_BYTES", 4)
    assert check_site.site_problems(site) == [f"{site} holds 5 bytes, over GitHub Pages' 4-byte limit"]


def test_reads_its_arguments_when_run_as_a_script(tmp_path, monkeypatch):
    monkeypatch.setattr(sys, "argv", ["check_site.py", str(tmp_path)])
    with pytest.raises(SystemExit) as exit_info:
        runpy.run_path(str(ROOT / "actions" / "check-site" / "check_site.py"), run_name="__main__")
    assert exit_info.value.code == 1
