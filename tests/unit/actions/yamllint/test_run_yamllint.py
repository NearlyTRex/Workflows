"""run_yamllint.py: which files it lints, and by which rules."""

import subprocess

import pytest

from script_helpers import load_script

yaml = load_script("actions/yamllint/run_yamllint.py")


@pytest.fixture
def lint(tmp_path, monkeypatch):
    """A function that runs main where git tracks the files given: (status, yamllint's arguments)."""
    monkeypatch.chdir(tmp_path)

    def run_main(tracked):
        commands = []

        def run(command, *, capture_output=False, text=False, check):
            assert capture_output == text == check == (command[0] == "git")
            commands.append(command)
            return subprocess.CompletedProcess(command, 0 if command[0] == "git" else 3, tracked)
        return yaml.main(["yamllint"], run), commands[1:]
    return run_main


def test_without_a_config_only_errors_count(lint):
    assert lint("a.yml\0b c.yaml\0") == (3, [["yamllint", "--format", "github", *yaml.ERRORS_ONLY, "a.yml", "b c.yaml"]])


@pytest.mark.parametrize("config", [".yamllint", ".yamllint.yaml", ".yamllint.yml"])
def test_the_repos_own_config_decides(lint, tmp_path, config):
    (tmp_path / config).touch()

    assert lint("a.yml\0") == (3, [["yamllint", "--format", "github", "a.yml"]])


def test_a_repo_without_yaml_passes(lint, capsys):
    assert lint("") == (0, [])
    assert capsys.readouterr().out == "No tracked YAML files\n"
