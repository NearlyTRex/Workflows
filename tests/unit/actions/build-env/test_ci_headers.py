"""ci_headers.py: which headers it checks, with which options, and how it counts them."""

import json
import subprocess
import sys

import pytest

from script_helpers import load_script

headers = load_script("actions/build-env/ci_headers.py")

# Fails a header holding BAD, by the message in it, and logs its arguments
FAKE_COMPILER = """\
import json, os, re, sys
source = sys.stdin.read()
path = re.match('#include "(.*)"\\n', source)[1]
assert source == f'#include "{path}"\\n' * 2
with open(os.environ["LOG"], "a") as log:
    log.write(json.dumps([path, *sys.argv[1:]]) + "\\n")
text = open(path).read()
if "BAD" in text:
    sys.exit(text.replace("HERE", path))
"""


@pytest.fixture
def project(tmp_path, monkeypatch):
    """A function that writes files, all tracked, with a database of the sources, and runs ci-headers on them."""
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("LOG", str(tmp_path / "log"))
    monkeypatch.delenv("GITHUB_ACTIONS", raising=False)
    fake = tmp_path / "c++"
    fake.write_text(f"#!{sys.executable}\n{FAKE_COMPILER}")
    fake.chmod(0o755)
    run_program = subprocess.run

    def run(command, *, check, **options):
        if command[0] != "git":
            return run_program(command, check=check, **options)
        tracked = "\0".join([*(path.relative_to(tmp_path).as_posix() for path in tmp_path.rglob("*.h*")), "deleted.h", ""])
        return subprocess.CompletedProcess(command, 0, tracked)
    monkeypatch.setattr(headers.subprocess, "run", run)

    def check(files, *args, command=f"{fake} -c SOURCE -o out.o"):
        for name, text in {"build/made.h": "BAD", **files}.items():
            (tmp_path / name).parent.mkdir(parents=True, exist_ok=True)
            (tmp_path / name).write_text(text)
        (tmp_path / "build" / "compile_commands.json").write_text(json.dumps(
            [{"directory": str(tmp_path), "file": name, "command": command.replace("SOURCE", name)}
             for name in files if not name.endswith(("h", "hpp"))]))
        return headers.main(["-p", "build", *args])
    return check


def test_a_header_that_needs_another_first_fails(project, capsys, tmp_path):
    files = {"src/a.cpp": "", "src/a.h": "BAD\nHERE:3:7: error: unknown type name 'x'\nother:1:1: error: more", "src/b.hpp": ""}

    assert project(files) == 1
    out = capsys.readouterr().out
    assert out.startswith("src/a.h: unknown type name 'x' (at src/a.h:3)\n\nTo fix: include what the header uses")
    assert "ci-headers: 1 findings, 0 allowed: fix the new ones\nheaders: 2 compiled by themselves, 1 failed\n" in out
    assert "::error" not in out


@pytest.mark.parametrize("allowed, status, message", [(1, 0, "1 failed"), (2, 1, "lower --allowed to 1 so they stay fixed")])
def test_the_count_is_held_both_ways(project, capsys, allowed, status, message):
    assert project({"a.cpp": "", "a.h": "BAD crash"}, "--allowed", str(allowed)) == status
    assert message in capsys.readouterr().out


def test_github_gets_an_annotation_for_each(project, capsys, monkeypatch):
    monkeypatch.setenv("GITHUB_ACTIONS", "true")

    assert project({"a.cpp": "", "a.h": "BAD\nlast words"}) == 1
    assert "::error file=a.h::doesn't compile by itself: last words\n" in capsys.readouterr().out
    assert project({"a.cpp": "", "a.h": "BAD"}, "--allowed", "1") == 0
    assert "::error" not in capsys.readouterr().out


def test_files_and_exclude_choose_the_headers(project, capsys):
    files = {"src/a.cpp": "", "src/a.h": "", "src/win.h": "BAD", "lib/b.h": "BAD"}

    assert project(files, "--files", "/src/", "--exclude", r"win\.h$") == 0
    assert "headers: 1 compiled by themselves, 0 failed" in capsys.readouterr().out


def test_the_sources_options_are_kept_less_those_for_its_own_files(project, tmp_path):
    options = "-I inc -DA=1 -MD -MT x.o -MF x.d -include pch.h -Winvalid-pch @x.modmap -fmodules-ts -std=c++20"

    assert project({"a.cpp": "", "a.h": ""}, command=f"{tmp_path}/c++ {options} -o a.o -c {tmp_path}/SOURCE") == 0
    assert json.loads((tmp_path / "log").read_text()) == [
        str(tmp_path / "a.h"), "-I", "inc", "-DA=1", "-std=c++20", "-w", "-fsyntax-only", "-x", "c++", "-"]


def test_arguments_may_come_as_a_list():
    assert headers.compile_options({"directory": "/d", "file": "a.c", "arguments": ["cc", "-DA=b c", "-c", "a.c"]}) == ["cc", "-DA=b c"]


@pytest.mark.parametrize("header, expected", [
    ("/r/src/a.h", "/r/src/a.c"), ("/r/src/a.hpp", "/r/src/b.cpp"), ("/r/lib/x/c.h", "/r/lib/x/deep.cpp"), ("/r/lib/d.h", "/r/lib/z.cpp"), ("/r/else/d.h", "/r/main.cpp"),
])
def test_the_nearest_source_that_fits_gives_the_options(tmp_path, header, expected):
    sources = [headers.Source(headers.Path(path), "/r", []) for path in (
        "/r/lib/x/deep.cpp", "/r/lib/z.cpp", "/r/src/b.cpp", "/r/src/a.c", "/r/main.cpp")]

    assert str(headers.nearest(headers.Path(header), sources).path) == expected


def test_a_c_projects_headers_are_compiled_as_c(project, tmp_path):
    assert project({"a.c": "", "a.h": "", "b.hpp": ""}) == 0
    assert [json.loads(line)[-2] for line in (tmp_path / "log").read_text().splitlines()] == ["c", "c"]


def test_a_compiler_that_says_nothing_still_fails(project, capsys, tmp_path):
    (tmp_path / "quiet").write_text("#!/bin/sh\nexit 4\n")
    (tmp_path / "quiet").chmod(0o755)

    assert project({"a.cpp": "", "a.h": ""}, command=f"{tmp_path}/quiet SOURCE") == 1
    assert "a.h: the compiler exited with 4" in capsys.readouterr().out


@pytest.mark.parametrize("files, command, problem", [
    ({"a.cpp": ""}, "c++ SOURCE", "no header to check"), ({"a.h": ""}, "c++ SOURCE", "no source to check"),
    ({"a.cpp": "", "a.h": ""}, "ccache /vs/CL.exe SOURCE", "needs a build with GCC or Clang"),
])
def test_a_build_with_nothing_it_can_check_is_not_a_pass(project, capsys, files, command, problem):
    assert project(files, command=command) == 2
    assert problem in capsys.readouterr().err


def test_no_database_is_not_a_pass(tmp_path, capsys):
    assert headers.main(["-p", str(tmp_path)]) == 2
    assert "CMAKE_EXPORT_COMPILE_COMMANDS=ON" in capsys.readouterr().err
