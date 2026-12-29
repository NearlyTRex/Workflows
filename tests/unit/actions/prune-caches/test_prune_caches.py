"""prune_caches.py, with a stand-in for gh api."""

import json
import subprocess

import pytest

from script_helpers import load_script

prune_caches = load_script("actions/prune-caches/prune_caches.py")

MAIN = "refs/heads/main"
HASH = "0123456789abcdef" * 4


def cache(number, key, ref=MAIN, version="v1"):
    """A cache as GitHub lists it; a higher number is a newer one."""
    return {"id": number, "key": key, "ref": ref, "version": version, "size_in_bytes": 500_000_000,
            "created_at": f"2026-01-{number:02}T00:00:00Z"}


class FakeApi:
    """gh api over a list of caches and the states of pull requests."""

    def __init__(self, caches, pulls=None, undeletable=()):
        self.caches, self.pulls, self.undeletable = caches, pulls or {}, undeletable
        self.deleted = []

    def __call__(self, *args):
        path = next(arg for arg in args if arg.startswith("repos/owner/repo/"))
        number = path.rsplit("/", 1)[1]
        if "/pulls/" in path:
            return f"{self.pulls[number]}\n"
        if "DELETE" not in args:
            return "".join(f"{json.dumps(item)}\n" for item in self.caches)
        if int(number) in self.undeletable:
            raise subprocess.CalledProcessError(1, "gh", stderr="HTTP 404\n")
        self.deleted.append(int(number))
        return ""


def deleted(caches, **options):
    """The ids main deletes of these caches."""
    api = FakeApi(caches, **options)
    assert prune_caches.main({"REPO": "owner/repo"}, api) == 0
    return sorted(api.deleted)


@pytest.mark.parametrize("name", ["ccache-Linux-app@{}-1", "rolling-Linux-app@{}-1"])
def test_only_the_newest_of_a_name_is_kept(name):
    assert deleted([cache(number, name.format(number)) for number in (2, 3, 1)]) == [1, 2]


def test_old_dependencies_go_when_their_files_change():
    assert deleted([cache(1, f"cpp-build-Linux-app-{HASH}"), cache(2, f"cpp-build-Linux-app-{HASH[::-1]}")]) == [1]


@pytest.mark.parametrize("other", [
    cache(1, "ccache-Linux-app-arm@1-1"),
    cache(1, "ccache-Linux-app@1-1", ref="refs/heads/other"),
    cache(1, "ccache-Linux-app@1-1", version="v2"),
    cache(1, "setup-python-Linux-x64"),
])
def test_another_name_branch_version_or_owner_is_left_alone(other):
    assert deleted([other, cache(2, "ccache-Linux-app@2-1")]) == []


def test_a_closed_pull_request_loses_all_its_caches():
    caches = [cache(1, "ccache-Linux-app@1-1", ref="refs/pull/7/merge"),
              cache(2, "ccache-Linux-app@2-1", ref="refs/pull/8/merge"),
              cache(3, "pip-Linux", ref="refs/pull/7/merge")]
    assert deleted(caches, pulls={"7": "closed", "8": "open"}) == [1]


def test_a_dry_run_deletes_nothing(capsys):
    api = FakeApi([cache(1, "ccache-Linux-app@1-1"), cache(2, "ccache-Linux-app@2-1")])
    prune_caches.main({"REPO": "owner/repo", "DRY_RUN": "true"}, api)
    assert not api.deleted
    assert capsys.readouterr().out.splitlines() == [
        f"would delete 500 MB  {MAIN}  ccache-Linux-app@1-1", "0.5 GB of 1.0 GB could be freed"]


def test_a_cache_already_gone_is_a_warning(capsys):
    caches = [cache(number, f"ccache-Linux-app@{number}-1") for number in (1, 2, 3)]
    assert deleted(caches, undeletable=(1,)) == [2]
    assert capsys.readouterr().out.splitlines() == [
        "::warning::ccache-Linux-app@1-1 was not deleted: HTTP 404",
        f"deleted 500 MB  {MAIN}  ccache-Linux-app@2-1", "0.5 GB of 1.5 GB was freed"]


def test_gh_and_the_process_environment_by_default(monkeypatch, capsys):
    calls = []

    def run(command, **options):
        calls.append((command[:3], options["check"]))
        return subprocess.CompletedProcess(command, 0, stdout="")

    monkeypatch.setattr(prune_caches.subprocess, "run", run)
    monkeypatch.setenv("REPO", "owner/repo")
    monkeypatch.delenv("DRY_RUN", raising=False)
    assert prune_caches.main() == 0
    assert calls == [(["gh", "api", "--paginate"], True)]
    assert capsys.readouterr().out == "0.0 GB of 0.0 GB was freed\n"
