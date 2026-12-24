"""ci_headers.py over a real repository, with a real compiler."""

import json
import shutil
import subprocess

import pytest

from script_helpers import load_script

headers = load_script("actions/build-env/ci_headers.py")

pytestmark = [pytest.mark.integration, pytest.mark.requires_binary("git", "g++")]


def test_a_header_that_leans_on_another_or_has_no_guard_fails(tmp_path, monkeypatch, capsys):
    monkeypatch.chdir(tmp_path)
    for name, text in {
            "a.cpp": "#include <string>\n#include \"needs.h\"\n", "needs.h": "#pragma once\nstd::string name();\n",
            "guarded.h": "#pragma once\n#include <string>\nstruct Good { std::string name; };\n", "twice.hpp": "struct Twice {};\n"}.items():
        (tmp_path / name).write_text(text)
    git = shutil.which("git")
    subprocess.run([git, "init", "-q"], check=True)
    subprocess.run([git, "add", "."], check=True)
    (tmp_path / "untracked.h").write_text("nonsense")
    (tmp_path / "build").mkdir()
    (tmp_path / "build" / "compile_commands.json").write_text(json.dumps(
        [{"directory": str(tmp_path), "file": "a.cpp", "command": "g++ -std=c++17 -Werror -o a.o -c a.cpp"}]))

    assert headers.main(["-p", "build"]) == 1
    out = capsys.readouterr().out
    assert "needs.h: " in out and "(at needs.h:2)" in out
    assert "twice.hpp: " in out and "(at twice.hpp:1)" in out
    assert "headers: 3 compiled by themselves, 2 failed" in out
