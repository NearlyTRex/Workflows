"""ci_cppcheck.py, with a stand-in for Cppcheck that prints findings from the sources it is given."""

import json
import sys

import pytest

from script_helpers import load_script

ci_cppcheck = load_script("actions/build-env/ci_cppcheck.py")

# Reports each line of a source holding BAD, a header twice as two sources would, and its arguments
FAKE_CPPCHECK = """\
import json, os, sys
if "--broken" in sys.argv:
    sys.exit("no such library")
with open(os.environ["LOG"], "w") as log:
    json.dump(sys.argv[1:], log)
database = next(a for a in sys.argv if a.startswith("--project=")).split("=", 1)[1]
print("noise", file=sys.stderr)
for entry in json.load(open(database)):
    for number, line in enumerate(open(entry["file"]), 1):
        if "BAD" in line:
            print(entry["file"], number, 5, "error", "badThing", "bad\\tthing", sep="\\t", file=sys.stderr)
    for header in ("src/a.h", "build/made.h", "/usr/include/x.h"):
        print(header, 1, 1, "warning", "headerThing", "in a header", sep="\\t", file=sys.stderr)
    print(entry["file"], 0, 0, "information", "note", "ignored", sep="\\t", file=sys.stderr)
"""


@pytest.fixture
def project(tmp_path, monkeypatch):
    """A function that writes sources and their compilation database, and runs ci-cppcheck on them."""
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("LOG", str(tmp_path / "log"))
    monkeypatch.delenv("GITHUB_ACTIONS", raising=False)
    monkeypatch.delenv("GITHUB_STEP_SUMMARY", raising=False)
    fake = tmp_path / "cppcheck"
    fake.write_text(f"#!{sys.executable}\n{FAKE_CPPCHECK}")
    fake.chmod(0o755)
    (tmp_path / "build").mkdir()
    (tmp_path / "src").mkdir()

    def run(sources, *args):
        for name, text in sources.items():
            (tmp_path / name).write_text(text)
        (tmp_path / "build" / "compile_commands.json").write_text(json.dumps(
            [{"directory": str(tmp_path), "file": name, "command": "c++"} for name in sources]))
        return ci_cppcheck.main(["-p", "build", "--cppcheck", str(fake), *args])
    return run


def test_findings_fail_and_each_is_listed_once(project, capsys):
    assert project({"src/a.cpp": "ok\nBAD\n", "src/b.cpp": "ok\n"}) == 1
    out = capsys.readouterr().out
    assert out.splitlines()[:2] == ["src/a.cpp:2:5: error: bad\tthing [badThing]", "src/a.h:1:1: warning: in a header [headerThing]"]
    assert "cppcheck: 2 files, 2 findings in" in out and "2 findings, 0 allowed: fix the new ones" in out
    assert "::error" not in out


@pytest.mark.parametrize("allowed,status,message", [
    (2, 0, ""), (1, 1, "2 findings, 1 allowed"), (3, 1, "lower --allowed to 2 so they stay fixed")])
def test_the_count_is_held_both_ways(project, capsys, allowed, status, message):
    assert project({"src/a.cpp": "BAD\n"}, "--allowed", str(allowed)) == status
    assert message in capsys.readouterr().out


def test_an_excluded_file_and_header_are_left_out(project, capsys):
    assert project({"src/a.cpp": "ok\n", "src/b.cpp": "BAD\n"}, "--exclude", r"b\.cpp|a\.h") == 0
    assert "1 files, 0 findings" in capsys.readouterr().out


def test_cppcheck_gets_its_options(project, tmp_path):
    project({"src/a.cpp": "ok\n"}, "--enable", "style", "--cache-dir", "cache/x", "-j", "3", "--", "-DX=")
    given = json.loads((tmp_path / "log").read_text())
    assert {"--enable=style", "--cppcheck-build-dir=cache/x", "--inline-suppr", "-DX="} <= set(given)
    assert given[-1] == "-DX=" and "--" not in given
    assert given[given.index("-j") + 1] == "3" and (tmp_path / "cache" / "x").is_dir()


def test_on_github_new_findings_are_annotated_and_summarised(project, capsys, monkeypatch, tmp_path):
    monkeypatch.setenv("GITHUB_ACTIONS", "true")
    monkeypatch.setenv("GITHUB_STEP_SUMMARY", str(tmp_path / "summary"))
    project({"src/a.cpp": "BAD\n"})
    assert "::error file=src/a.cpp,line=1,col=5::bad\tthing [badThing]" in capsys.readouterr().out
    assert (tmp_path / "summary").read_text().split("\n", 1)[1] == (
        "\n**2 findings, 0 allowed: fix the new ones**\n\n| Check | Findings |\n|---|---|\n"
        "| `badThing` | 1 |\n| `headerThing` | 1 |\n\n")
    project({"src/a.cpp": "BAD\n"}, "--allowed", "2")
    assert "::error" not in capsys.readouterr().out
    (tmp_path / "summary").unlink()
    project({"src/a.cpp": "ok\n"}, "--exclude", "a.h")
    assert "| Check |" not in (tmp_path / "summary").read_text()


def test_the_build_directory_is_needed(capsys):
    with pytest.raises(SystemExit):
        ci_cppcheck.main([])
    assert "required: -p" in capsys.readouterr().err


def test_what_cannot_be_checked_is_not_a_pass(project, capsys, tmp_path):
    assert project({"src/a.cpp": "ok\n"}, "--", "--broken") == 2
    assert "cppcheck failed\nno such library" in capsys.readouterr().err
    assert project({"src/a.cpp": "ok\n"}, "--files", "nowhere") == 2
    assert "no file to check" in capsys.readouterr().err
    (tmp_path / "build" / "compile_commands.json").unlink()
    assert ci_cppcheck.main(["-p", "build"]) == 2
    assert "CMAKE_EXPORT_COMPILE_COMMANDS" in capsys.readouterr().err
