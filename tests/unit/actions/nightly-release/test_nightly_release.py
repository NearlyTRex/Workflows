"""nightly_release.py, with a stand-in for GitHub's releases and tags."""

import json
import re
import subprocess

import pytest

from script_helpers import load_script

nightly = load_script("actions/nightly-release/nightly_release.py")


class FakeGitHub:
    """gh over the tags and releases of o/r; fails the call whose words include fail."""

    def __init__(self, tags=None, releases=None, latest=None, fail=None):
        self.tags, self.releases = dict(tags or {}), dict(releases or {})
        self.latest, self.fail, self.calls = latest, fail, []

    def __call__(self, *args):
        self.calls.append(args)
        if self.fail and self.fail in " ".join(args):
            raise subprocess.CalledProcessError(1, ["gh", *args], stderr="HTTP 500\n")
        return json.dumps(self.answer(args))

    def answer(self, args):
        """What GitHub has, or does, for args."""
        if args[0] == "release":
            return self.release(args[1], args[2], args)
        path = next(arg for arg in args if arg.startswith("repos/o/r/")).removeprefix("repos/o/r/")
        name = path.rsplit("/", 1)[1] if "/" in path else ""
        if "DELETE" in args:
            return self.delete(path, name)
        if "PATCH" in args:
            return self.rename(int(name), dict(arg.split("=") for arg in args if "=" in arg))
        if path == "git/refs":
            fields = dict(arg.split("=") for arg in args if "=" in arg)
            self.tags[fields["ref"].removeprefix("refs/tags/")] = fields["sha"]
            return {}
        if path == "releases/latest":
            return self.found(self.latest and {"tag_name": self.latest})
        if path.startswith("git/matching-refs/tags/"):
            return [{"ref": f"refs/tags/{tag}", "object": {"sha": sha}} for tag, sha in self.tags.items() if tag.startswith(name)]
        if path.startswith("git/ref/"):
            return self.found(name in self.tags and {"object": {"sha": self.tags[name]}})
        return self.found(self.releases.get(name))

    def release(self, verb, tag, args):
        """gh release create, view or delete."""
        if verb == "create":
            self.releases[tag] = {"id": 2, "prerelease": True, "draft": True, "args": args}
        if verb == "delete":
            self.found(self.releases.pop(tag, None))
        return {"databaseId": self.releases[tag]["id"]} if verb == "view" else {}

    def delete(self, path, name):
        """Delete a tag, or a release by its id."""
        if path.startswith("git/refs/tags/"):
            del self.tags[name]
        else:
            self.releases = {tag: item for tag, item in self.releases.items() if item["id"] != int(name)}
        return {}

    def rename(self, number, fields):
        """Publish the release of that id under another tag, which must be free."""
        assert fields["tag_name"] not in self.releases
        old = next(tag for tag, item in self.releases.items() if item["id"] == number)
        self.releases[fields["tag_name"]] = {**self.releases.pop(old), "draft": fields["draft"] == "true"}
        return {}

    @staticmethod
    def found(item):
        """item, or gh's error for something that isn't there."""
        if not item:
            raise subprocess.CalledProcessError(1, ["gh", "api"], stderr="gh: Not Found (HTTP 404)\n")
        return item


@pytest.fixture
def env(tmp_path):
    """The environment of a run at commit new, with two assets."""
    assets = tmp_path / "assets"
    assets.mkdir()
    (assets / "app-linux.tar.gz").write_bytes(b"tar")
    (assets / "app-windows.zip").write_bytes(b"zip")
    return {"REPO": "o/r", "SHA": "newcommit", "TAG": "nightly", "RUN": "7-1", "TITLE": "App", "DATE": "2026-01-02",
            "ASSETS_DIR": str(assets), "RUNNER_TEMP": str(tmp_path), "GITHUB_OUTPUT": str(tmp_path / "out")}


def published():
    """GitHub with a nightly of commit old."""
    return FakeGitHub({"nightly": "old"}, {"nightly": {"id": 1, "prerelease": True}}, latest="v1.0.0")


@pytest.mark.parametrize(("tags", "force", "pending"), [
    ({}, "false", "true"),
    ({"nightly": "old"}, "false", "true"),
    ({"nightly": "newcommit"}, "false", "false"),
    ({"nightly": "newcommit"}, "true", "true"),
])
def test_a_nightly_is_pending_unless_it_is_of_this_commit(env, tmp_path, tags, force, pending):
    assert nightly.main(["check"], {**env, "FORCE": force}, FakeGitHub(tags)) == 0
    assert (tmp_path / "out").read_text() == f"pending={pending}\n"


@pytest.mark.parametrize("github", [published(), FakeGitHub()], ids=["replaced", "first"])
def test_the_new_builds_become_the_only_nightly(env, github):
    assert nightly.main(["publish"], env, github) == 0
    assert github.tags == {"nightly": "newcommit"}
    assert list(github.releases) == ["nightly"]
    release = github.releases["nightly"]
    assert (release["id"], release["draft"]) == (2, False)
    assert [arg.rsplit("/", 1)[-1] for arg in release["args"][-2:]] == ["app-linux.tar.gz", "app-windows.zip"]
    assert "App nightly (2026-01-02, newcomm)" in release["args"]


def test_the_title_has_todays_date_by_default(env):
    del env["DATE"]
    github = FakeGitHub()
    assert nightly.main(["publish"], env, github) == 0
    title = next(arg for arg in github.releases["nightly"]["args"] if arg.startswith("App nightly"))
    assert re.fullmatch(r"App nightly \(\d{4}-\d\d-\d\d, newcomm\)", title)


def test_a_failed_upload_leaves_the_last_nightly(env, capsys):
    github = published()
    github.fail = "release create"
    assert nightly.main(["publish"], env, github) == 1
    assert github.tags == {"nightly": "old"}
    assert list(github.releases) == ["nightly"]
    assert "::error::gh release create nightly-7-1 failed: HTTP 500" in capsys.readouterr().out


def test_a_failed_swap_leaves_no_draft(env):
    github = published()
    github.fail = "git/refs -f"
    assert nightly.main(["publish"], env, github) == 1
    assert github.releases == {}


def test_a_tag_left_by_a_failed_swap_is_deleted(env):
    github = published()
    github.fail = "PATCH"
    assert nightly.main(["publish"], env, github) == 1
    assert (github.tags, github.releases) == ({}, {})


def test_cleaning_up_after_a_failure_may_fail_too(env, capsys):
    github = published()
    github.fail = "r"
    assert nightly.discard(env, "nightly", "nightly-7-1", github) is None
    assert "Unable to check for a tag nightly left behind" in capsys.readouterr().out


@pytest.mark.parametrize(("tags", "pending"), [
    ({}, "true"),
    ({"nightly-20260101": "old", "nightly": "newcommit", "nightly-20260102-7-1": "newcommit"}, "true"),
    ({"nightly-20260101": "newcommit"}, "false"),
])
def test_a_dated_nightly_is_pending_unless_one_is_of_this_commit(env, tmp_path, tags, pending):
    assert nightly.main(["check"], {**env, "DATED": "true"}, FakeGitHub(tags)) == 0
    assert (tmp_path / "out").read_text() == f"pending={pending}\n"


@pytest.mark.parametrize(("before", "tag"), [
    ([], "nightly-20260102"),
    (["nightly-20260101"], "nightly-20260102"),
    (["nightly-20260102"], "nightly-20260102.2"),
    (["nightly-20260102.2", "nightly-20260101"], "nightly-20260102.3"),
])
def test_a_dated_nightly_gets_a_new_tag_and_the_ones_before_it_go(env, tmp_path, before, tag):
    releases = {name: {"id": number, "prerelease": True} for number, name in enumerate(before, 10)}
    github = FakeGitHub({**dict.fromkeys(before, "old"), "v1.0.0": "older"}, releases, latest="v1.0.0")
    assert nightly.main(["publish"], {**env, "DATED": "true"}, github) == 0
    assert github.tags == {"v1.0.0": "older", tag: "newcommit"}
    assert list(github.releases) == [tag]
    assert "App nightly (2026-01-02, newcomm)" in github.releases[tag]["args"]


def test_a_failed_dated_nightly_leaves_the_last_one(env):
    github = FakeGitHub({"nightly-20260101": "old"}, {"nightly-20260101": {"id": 1, "prerelease": True}}, fail="PATCH")
    assert nightly.main(["publish"], {**env, "DATED": "true"}, github) == 1
    assert github.tags == {"nightly-20260101": "old"}
    assert list(github.releases) == ["nightly-20260101"]


def test_only_prereleases_and_stray_tags_are_cleaned_up(env):
    github = FakeGitHub({"nightly-20260101": "old", "nightly-20251231": "older"}, {"nightly-20260101": {"id": 1, "prerelease": False}})
    assert nightly.main(["publish"], {**env, "DATED": "true"}, github) == 0
    assert set(github.tags) == {"nightly-20260101", "nightly-20260102"}


def test_a_nightly_of_the_source_alone_has_no_files(env, tmp_path):
    github = published()
    assert nightly.main(["publish"], {**env, "ASSETS_DIR": "", "CHECKSUMS": "true"}, github) == 0
    assert github.releases["nightly"]["args"][-1] == str(tmp_path / "nightly-notes.md")


def test_a_full_release_is_never_replaced(env, capsys):
    github = FakeGitHub({"nightly": "old"}, {"nightly": {"id": 1, "prerelease": False}})
    assert nightly.main(["publish"], env, github) == 1
    assert github.releases["nightly"]["id"] == 1
    assert "must not replace" in capsys.readouterr().out


def test_the_notes_link_the_changes_and_checksums_cover_the_assets(env, tmp_path):
    template = tmp_path / "template.md"
    template.write_text("{version} of {repository} at {commit}")
    github = published()
    assert nightly.main(["publish"], {**env, "NOTES_FILE": str(template), "CHECKSUMS": "true"}, github) == 0
    assert (tmp_path / "nightly-notes.md").read_text() == (
        "Built on 2026-01-02 from newcommit. "
        "[Changes since v1.0.0](https://github.com/o/r/compare/v1.0.0...newcommit).\n\n"
        "nightly of o/r at newcommit")
    sums = (tmp_path / "SHA256SUMS.txt").read_text().splitlines()
    assert [line.split("  ")[1] for line in sums] == ["app-linux.tar.gz", "app-windows.zip"]
    assert github.releases["nightly"]["args"][-1] == str(tmp_path / "SHA256SUMS.txt")


def test_without_a_release_there_is_nothing_to_compare(env, tmp_path):
    assert nightly.main(["publish"], env, FakeGitHub()) == 0
    assert (tmp_path / "nightly-notes.md").read_text() == "Built on 2026-01-02 from newcommit.\n"


def test_a_dry_run_changes_nothing(env, capsys):
    github = published()
    assert nightly.main(["publish"], {**env, "DRY_RUN": "true"}, github) == 0
    assert github.tags == {"nightly": "old"}
    assert github.releases == {"nightly": {"id": 1, "prerelease": True}}
    assert "gh release create nightly-7-1" in capsys.readouterr().out


def test_no_assets_is_an_error(env, tmp_path, capsys):
    (tmp_path / "empty").mkdir()
    assert nightly.main(["publish"], {**env, "ASSETS_DIR": str(tmp_path / "empty")}, published()) == 1
    assert "no assets were built" in capsys.readouterr().out


def test_assets_of_the_same_name_are_an_error(env, tmp_path, capsys):
    (tmp_path / "assets" / "more").mkdir()
    (tmp_path / "assets" / "more" / "app-windows.zip").write_bytes(b"other")
    assert nightly.main(["publish"], env, published()) == 1
    assert "more than one asset is named app-windows.zip" in capsys.readouterr().out


def test_a_failed_lookup_is_not_taken_for_a_missing_nightly(env, tmp_path):
    assert nightly.main(["check"], env, FakeGitHub(fail="git/ref/tags")) == 1
    assert not (tmp_path / "out").exists()


def test_main_runs_the_real_gh(env, tmp_path, monkeypatch):
    seen = []

    def run(args, **_options):
        seen.append(args)
        return subprocess.CompletedProcess(args, 0, stdout='{"object": {"sha": "newcommit"}}')

    monkeypatch.setattr(nightly.subprocess, "run", run)
    assert nightly.main(["check"], env) == 0
    assert seen == [["gh", "api", "repos/o/r/git/ref/tags/nightly"]]
    assert (tmp_path / "out").read_text() == "pending=false\n"
