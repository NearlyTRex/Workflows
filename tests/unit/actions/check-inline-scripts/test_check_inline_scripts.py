"""check_inline_scripts.py: which lines of a run step count as logic."""

import pytest

from script_helpers import load_script

inline = load_script("actions/check-inline-scripts/check_inline_scripts.py")


def step(script):
    """A workflow whose one step runs a script of one or more lines, the first on line 5."""
    return "jobs:\n  a:\n    steps:\n      - run: |\n" + "".join(f"          {line}\n" for line in script.split("\n")) + "        if: always()\n"


@pytest.mark.parametrize("line", [
    'if [ -n "$A" ]; then', "else", "elif x; then", "for a in b; do", "while true; do", "until x; do", 'case "$A" in',
    "build() {", "function build {", "if (-not $a) { throw 'x' }", "foreach ($a in $b) {", "switch ($a) {", "try {", "a=1; if x; then y; fi", "x && for a in b; do c; done",
])
def test_logic_is_found(line):
    assert inline.problems(step(line)) == [(5, line)]


@pytest.mark.parametrize("line", [
    'python3 "$SCRIPT" --if-needed', "x || exit 1", "echo for example, if you like", 'version="$(python3 a.py)"', "elsewhere --case",
    'if [ "$RUNNER_OS" = Windows ]; then python="python"; else python="python3"; fi',
    "if x; then y; fi  # inline-script: it runs before Python is there", "# inline-script: the same, above\nif x; then",
])
def test_commands_and_what_is_excused_are_not(line):
    assert inline.problems(step(line)) == []


def test_an_excuse_needs_a_reason_and_reaches_one_line():
    assert inline.problems(step("if x; then # inline-script:")) == [(5, "if x; then # inline-script:")]
    assert inline.problems(step("# inline-script: why\nif x; then\nfor a in b; do")) == [(7, "for a in b; do")]


@pytest.mark.parametrize("text, expected", [
    ("- run: if x; then y; fi\n", [1]), ('  run: "for a in b; do c; done"\n', [1]), ("  run: >-  # folded\n    a\n\n    if b\n", [4]),
    ("  run: |2-\n    if a\n  env: x\n    if: b\n", [2]), ("  script: |\n    if a\n", []), ("- name: if\n  if: x\n", []),
])
def test_only_run_steps_are_read(text, expected):
    assert [number for number, _ in inline.problems(text)] == expected


def test_workflows_and_actions_are_checked_unless_excluded(tmp_path, monkeypatch, capsys):
    monkeypatch.chdir(tmp_path)
    for name in (".github/workflows/ci.yml", ".github/workflows/self.yaml", "actions/a/action.yml", "other/b.yml"):
        (tmp_path / name).parent.mkdir(parents=True, exist_ok=True)
        (tmp_path / name).write_text(step("if x; then"))

    assert inline.main(["--exclude", "self"]) == 1
    assert capsys.readouterr().out.splitlines() == [
        f"::error file={name},line=5::move this into a script with a test, and run that: if x; then"
        for name in (".github/workflows/ci.yml", "actions/a/action.yml")]
    assert inline.main(["--exclude", ".", "other"]) == 0
    assert capsys.readouterr().out == "No logic in the run steps of 0 files\n"
