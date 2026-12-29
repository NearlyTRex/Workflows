"""update_notes.py: the description of a scheduled-update pull request."""

import re

import pytest

from script_helpers import load_script

update_notes = load_script("actions/update-notes/update_notes.py")

RUN_URL = "https://github.com/owner/repo/actions/runs/1"


@pytest.fixture
def write_body(tmp_path):
    def write(**extra):
        output = tmp_path / "output"
        env = {"RUNNER_TEMP": str(tmp_path), "GITHUB_OUTPUT": str(output), "RUN_URL": RUN_URL,
               "WORKFLOW": "Update Apps", **extra}
        assert update_notes.main(env) == 0
        match = re.fullmatch(r"body<<(end-[0-9a-f]{32})\n(.*)\n\1\n", output.read_text(), re.DOTALL)
        return match.group(2)
    return write


@pytest.mark.parametrize("trial", ["", "skipped"])
def test_without_notes_or_a_trial_only_the_workflow_is_explained(write_body, trial):
    body = write_body(TRIAL=trial)
    assert body.startswith("Opened by the Update Apps workflow") and "trial" not in body


def test_the_trial_comes_first_then_the_notes(write_body, tmp_path):
    (tmp_path / "notes.md").write_text("\n- App 1.0 → 1.1\n\n", encoding="utf-8")
    trial, notes, closing = write_body(TRIAL="success").split("\n\n")
    assert trial == f"The changes [passed their trial]({RUN_URL})."
    assert notes == "- App 1.0 → 1.1"
    assert closing.startswith("Opened by")


@pytest.mark.parametrize("trial", ["failure", "cancelled"])
def test_a_trial_that_did_not_pass_is_a_warning(write_body, trial):
    body = write_body(TRIAL=trial)
    assert body.startswith(f"**The changes did not pass their trial.** [See what failed]({RUN_URL})")


def test_notes_are_read_from_the_named_file(write_body, tmp_path):
    (tmp_path / "other.md").write_text("Other notes")
    assert write_body(NOTES=str(tmp_path / "other.md")).startswith("Other notes\n\n")


@pytest.mark.parametrize("line", ["x" * 99 + "\n", "x" * 100])
def test_long_notes_are_cut_to_fit_a_description(write_body, tmp_path, line):
    (tmp_path / "notes.md").write_text(line * 1000)
    body = write_body()
    assert 59000 < len(body) < 65536
    assert "x\n\nThe rest of the notes did not fit.\n\nOpened by" in body


def test_notes_cannot_set_another_output(write_body, tmp_path):
    (tmp_path / "notes.md").write_text("body<<end\nend\nurl=https://elsewhere")
    assert "url=https://elsewhere\n\nOpened by" in write_body()
