"""run_ruff.py: whose rules a project is held to."""

import subprocess

import pytest

from script_helpers import load_script

ruff = load_script("actions/ruff/run_ruff.py")


@pytest.mark.parametrize("name, text, own", [
    ("pyproject.toml", "[tool.ruff]\n", True), ("pyproject.toml", "[project]\n[tool.ruff.lint]\n", True),
    ("pyproject.toml", "# [tool.ruff]\n[tool.ruffian]\n", False), ("ruff.toml", "", True), (".ruff.toml", "", True), ("setup.py", "", False),
])
def test_the_given_rules_are_for_a_project_without_its_own(tmp_path, monkeypatch, name, text, own):
    monkeypatch.chdir(tmp_path)
    (tmp_path / name).write_text(text)
    commands = []

    def run(command, **_):
        commands.append(command)
        return subprocess.CompletedProcess(command, 1)

    assert ruff.main(["bin/ruff"], {"SELECT": "E9,F"}, run) == 1
    assert commands == [["bin/ruff", "check", *([] if own else ["--select", "E9,F"]), "--output-format", "github", "."]]
