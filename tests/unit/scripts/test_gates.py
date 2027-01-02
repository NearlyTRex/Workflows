"""gates.py with the installs, git and the plan stood in for; the gates it runs are small real programs."""

import subprocess
import sys

import pytest

import gate_plan
import gates


@pytest.fixture(autouse=True)
def cache(tmp_path, monkeypatch):
    monkeypatch.setenv("XDG_CACHE_HOME", str(tmp_path / "cache"))
    return tmp_path / "cache" / "nearlytrex-workflows"


def saying(name, text="", status=0, **fields):
    command = (sys.executable, "-c", "import sys; print(sys.argv[1]); sys.exit(int(sys.argv[2]))", text, str(status))
    return gate_plan.Gate(name, gate_plan.QUICK, command, **fields)


@pytest.fixture
def run(tmp_path, monkeypatch):
    """Run the command over some gates in a repo at tmp_path."""
    def start(planned, *arguments, elsewhere=()):
        monkeypatch.setattr(gates, "tools_directory", lambda: tmp_path)
        monkeypatch.setattr(gates, "project_python", lambda root, wanted: tmp_path / "bin" / "python")
        monkeypatch.setattr(gates, "read_workflows", lambda directory, python: {})
        monkeypatch.setattr(gates, "git", lambda root, *wanted: str(tmp_path).encode() + b"\n")
        monkeypatch.setattr(gate_plan, "fork_ref", lambda root: "main")

        def plan(repo, workflows, library, install):
            install("wanted")
            return list(planned), list(elsewhere)
        monkeypatch.setattr(gate_plan, "plan", plan)
        return gates.main([str(tmp_path), *arguments])
    return start


# Running the gates


def test_the_first_failure_stops_the_run(run, capsys):
    planned = [saying("One"), saying("Two", "a.py:1: broken", 1), saying("Three", "", 1)]
    assert run(planned) == 1
    said = capsys.readouterr()
    assert said.out == "Two failed:\na.py:1: broken\n"
    assert [line.split(" (")[0] for line in said.err.splitlines()] == ["ok    One", "FAIL  Two"]


def test_every_failure_is_told_when_asked(run, capsys):
    assert run([saying("One", "a", 1), saying("Two", "b", 1)], "--keep-going") == 1
    assert capsys.readouterr().out == "One failed:\na\n\nTwo failed:\nb\n"


def test_a_clean_run_says_what_is_left_to_github(run, capsys):
    skipped = gate_plan.Gate("PowerShell", 0, missing="pwsh is not installed")
    assert run([saying("One"), skipped], elsewhere=["CodeQL"]) == 0
    said = capsys.readouterr()
    assert said.out == "Only GitHub runs: CodeQL\n"
    assert "skip  PowerShell: pwsh is not installed" in said.err


def test_the_list_runs_nothing(run, capsys):
    skipped = gate_plan.Gate("PowerShell", 0, missing="pwsh is not installed")
    assert run([saying("One", "", 1), skipped], "--list") == 0
    assert capsys.readouterr().out == "One\nPowerShell (skipped: pwsh is not installed)\n"


def test_gates_are_chosen_by_name(run, capsys):
    planned = [saying("One", "", 1), saying("Two"), saying("Three", "", 1)]
    assert run(planned, "--only", "two", "--only", "Three", "--skip", "three") == 0
    assert run(planned, "--only", "four") == 1
    assert "no gate is named four; there are: One, Two, Three" in capsys.readouterr().err


def test_the_projects_python_is_installed_only_for_a_gate_that_runs_in_it(run, monkeypatch, tmp_path):
    tests = saying("Tests")._replace(rank=gate_plan.TESTS)
    planned, installed = [saying("One"), tests], []

    def go(*arguments):
        # run() stands in for the install, so count the calls to what it put there
        status = run(planned, *arguments)
        stand_in = gates.project_python
        monkeypatch.setattr(gates, "project_python", lambda root, wanted: installed.append(wanted) or stand_in(root, wanted))
        args = gates.parse_args([str(tmp_path), *arguments])
        gates.planned(tmp_path, args)
        return status
    assert (go("--skip", "Tests"), installed) == (0, [])
    assert (go(), installed) == (0, ["wanted"])


def test_a_loosened_gate_is_allowed_when_asked(run):
    reads = (sys.executable, "-c", "import os, sys; sys.exit(os.environ.get('ALLOWED') != 'true')")
    guard = gate_plan.Gate("Gate Guard", 0, reads)
    assert run([guard]) == 1
    assert run([guard, saying("One")], "--gate-change") == 0


def test_a_long_failure_is_cut_to_its_end(run, capsys, cache):
    assert run([saying("One", "\n".join(map(str, range(400))), 1)]) == 1
    lines = capsys.readouterr().out.splitlines()
    log = next(cache.glob("runs-*/failure.log"))
    assert lines[1:3] == [f"... the first 250 lines are in {log}", "250"]
    assert log.read_text().startswith("0\n1\n")


def test_tests_run_in_the_projects_python_beside_its_node_programs(tmp_path, monkeypatch):
    monkeypatch.setenv("GITHUB_ACTIONS", "true")
    gate = gate_plan.Gate("Tests", gate_plan.TESTS, ("bash",), "app", (("A", "1"),), programs="/project/bin")
    env = gates.run_environment(tmp_path, gate, tmp_path)
    assert env["PATH"].split(":")[:2] == ["/project/bin", str(tmp_path / "app" / "node_modules" / ".bin")]
    assert (env["A"], env["COVERAGE_FILE"], "GITHUB_ACTIONS" in env) == ("1", str(tmp_path / "coverage"), False)


def test_a_gate_finds_its_own_programs_before_any_other(tmp_path, run):
    program = tmp_path / "own" / "ruff"
    program.parent.mkdir()
    program.write_text("#!/bin/sh\nexit 7\n")
    program.chmod(0o755)
    command = (sys.executable, "-c", "import subprocess, sys; sys.exit(subprocess.run(['ruff']).returncode != 7)")
    assert run([gate_plan.Gate("Tests", 0, command, programs=str(program.parent))]) == 0


@pytest.mark.parametrize("line, expected", [
    ("plain: text", "plain: text"),
    ("::error file=a.yml,line=3::move this%0Aplease", "a.yml:3: move this\nplease"),
    ("::error title=ruff (F401),file=/x/a.py,line=1,col=8::a.py:1:8: F401 unused", "/x/a.py:1: a.py:1:8: F401 unused"),
    ("::error file=a.py,line=1::a.py:1:8: F401 unused", "a.py:1:8: F401 unused"),
    ("::warning::100%25 of it", "100% of it"),
])
def test_an_annotation_is_told_by_file_and_line(line, expected):
    assert gates.readable(line) == expected


# Installing


@pytest.fixture
def commands(monkeypatch):
    """The installers run, none of which does anything but make the environment's folder."""
    found = []

    def fake(command, **options):
        found.append((list(map(str, command)), options))
        if "venv" in command:
            (gates.Path(command[-1]) / "bin").mkdir(parents=True)
    monkeypatch.setattr(gates, "checked", fake)
    return found


def test_the_tools_are_installed_once_from_the_locks(commands, cache):
    first = gates.tools_directory()
    count = len(commands)
    assert gates.tools_directory() == first
    assert (count, len(commands)) == (3, 3)
    assert [command[-1].rsplit("/", 2)[-2] for command, _ in commands[1:]] == ["setup-tools", "clang-format"]


def test_a_changed_lock_replaces_the_projects_environment(commands, cache, tmp_path, monkeypatch):
    monkeypatch.setattr(gates.shutil, "which", lambda name: f"/bin/{name}")
    (tmp_path / "app").mkdir()
    lock = tmp_path / "app" / "lock.txt"
    wanted = gate_plan.Python("3.14", "app", "lock.txt", False)
    lock.write_text("a")
    first = gates.project_python(tmp_path, wanted)
    lock.write_text("b")
    second = gates.project_python(tmp_path, wanted)
    assert commands[0][0][0] == "/bin/python3.14"
    assert commands[1][1]["env"]["LOCK"] == "lock.txt"
    assert second.parent.is_dir()
    assert not first.parent.exists()


def test_node_packages_are_installed_when_there_are_none(commands, tmp_path):
    wanted = gate_plan.Python("3.12", ".", "gone.txt", True)
    gates.project_python(tmp_path, wanted)
    assert commands[0][0][:2] == ["npm", "ci"]
    (tmp_path / "node_modules").mkdir()
    commands.clear()
    gates.project_python(tmp_path, wanted)
    assert commands == []


def test_an_installer_that_fails_says_why():
    with pytest.raises(gates.GatesError, match="failed:\nbroke"):
        gates.checked([sys.executable, "-c", "import sys; print('broke'); sys.exit(1)"])
    gates.checked([sys.executable, "-c", ""])


# Reading the workflows


def test_workflows_are_read_by_a_python_with_yaml(tmp_path):
    (tmp_path / "ci.yml").write_text("on: push\njobs: {}\n")
    assert gates.read_workflows(tmp_path, sys.executable) == {"ci.yml": {"true": "push", "jobs": {}}}
    (tmp_path / "bad.yaml").write_text("a: [\n")
    with pytest.raises(gates.GatesError, match="does not parse"):
        gates.read_workflows(tmp_path, sys.executable)


def test_outside_a_repository_nothing_can_run(monkeypatch, tmp_path, capsys):
    def fail(root, *arguments):
        raise subprocess.CalledProcessError(128, "git")
    monkeypatch.setattr(gates, "git", fail)
    assert gates.main([str(tmp_path)]) == 1
    assert "The gates could not run" in capsys.readouterr().err
