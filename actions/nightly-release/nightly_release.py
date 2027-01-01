"""Keep one prerelease, under a tag that moves, holding the newest builds of a branch.

check writes pending=true to $GITHUB_OUTPUT unless a nightly is already at SHA, or FORCE is true.

publish uploads the assets to a draft under a tag of its own, and only then deletes the release
before it and gives the draft its tag, so a failed upload leaves the last nightly in place. A
release that isn't a prerelease is never replaced. With DRY_RUN=true it prepares everything and
prints the gh commands instead of running them.

With DATED=true each nightly has a new tag, TAG-YYYYMMDD, and the ones before it are deleted once
it is out. Immutable releases need that: GitHub never lets one's tag be used again.

Reads REPO, SHA, TAG and DATED from the environment; publish also RUN, TITLE, ASSETS_DIR, empty
for a nightly of the source alone, CHECKSUMS, NOTES_FILE, DRY_RUN, RUNNER_TEMP and DATE, today's
in UTC when it isn't set.
"""

import datetime
import hashlib
import json
import os
import re
import shlex
import subprocess
import sys
from pathlib import Path


class Failure(Exception):
    """Why there is no new nightly."""


def gh(*args):
    """What gh prints for args; raises CalledProcessError when it fails."""
    return subprocess.run(["gh", *args], check=True, capture_output=True, text=True).stdout


def get(api, path):
    """GitHub's answer for path, or None when it has no such thing."""
    try:
        return json.loads(api("api", path))
    except subprocess.CalledProcessError as error:
        if "HTTP 404" in error.stderr:
            return None
        raise


def dated_tags(env, api):
    """The commit each dated nightly's tag is at, by tag."""
    refs = json.loads(api("api", f"repos/{env['REPO']}/git/matching-refs/tags/{env['TAG']}-"))
    tags = {ref["ref"].removeprefix("refs/tags/"): ref["object"]["sha"] for ref in refs}
    return {tag: sha for tag, sha in tags.items() if re.fullmatch(rf"{re.escape(env['TAG'])}-\d{{8}}(\.\d+)?", tag)}


def next_dated_tag(env, tags):
    """Today's tag, numbered from .2 when tags has one of today's."""
    today = f"{env['TAG']}-{env['DATE'].replace('-', '')}"
    numbers = [int(tag.removeprefix(today).lstrip(".") or 1) for tag in tags if tag.split(".")[0] == today]
    return f"{today}.{max(numbers) + 1}" if numbers else today


def check(env, api=gh):
    """Write whether the newest nightly is out of date."""
    if env.get("DATED") == "true":
        current = env["SHA"] in dated_tags(env, api).values()
    else:
        ref = get(api, f"repos/{env['REPO']}/git/ref/tags/{env['TAG']}")
        current = ref is not None and ref["object"]["sha"] == env["SHA"]
    pending = not current or env.get("FORCE") == "true"
    print(f"{env['TAG']} is {'already' if current else 'not'} at {env['SHA'][:7]}")
    with open(env["GITHUB_OUTPUT"], "a", encoding="utf-8") as out:
        out.write(f"pending={'true' if pending else 'false'}\n")


def collect(directory):
    """The files under directory, sorted; fails when there are none or two share a name. None without a directory."""
    if not directory:
        return []
    assets = sorted(path for path in Path(directory).rglob("*") if path.is_file())
    if not assets:
        raise Failure("no assets were built")
    names = [path.name for path in assets]
    twice = sorted({name for name in names if names.count(name) > 1})
    if twice:
        raise Failure(f"more than one asset is named {', '.join(twice)}")
    return assets


def checksums(assets):
    """SHA256SUMS text for assets, one sha256sum-style line each."""
    return "".join(f"{hashlib.sha256(path.read_bytes()).hexdigest()}  {path.name}\n" for path in assets)


def render_notes(env, latest):
    """NOTES_FILE with its placeholders filled in, then the commit and what changed since latest."""
    repo, sha = env["REPO"], env["SHA"]
    built = f"Built on {env['DATE']} from {sha}."
    if latest:
        built += f" [Changes since {latest}](https://github.com/{repo}/compare/{latest}...{sha})."
    if not env.get("NOTES_FILE"):
        return f"{built}\n"
    notes = Path(env["NOTES_FILE"]).read_text(encoding="utf-8")
    for name, value in {"tag": env["TAG"], "version": env["TAG"], "commit": sha, "repository": repo}.items():
        notes = notes.replace(f"{{{name}}}", value)
    return f"{built}\n\n{notes}"


def swap(env, tag, old, draft, api):
    """Delete the old release and its tag, and publish draft under that tag at SHA."""
    repo = env["REPO"]
    release = json.loads(api("release", "view", draft, "--repo", repo, "--json", "databaseId"))["databaseId"]
    if old:
        api("api", "-X", "DELETE", f"repos/{repo}/releases/{old['id']}")
    if get(api, f"repos/{repo}/git/ref/tags/{tag}"):
        api("api", "-X", "DELETE", f"repos/{repo}/git/refs/tags/{tag}")
    api("api", f"repos/{repo}/git/refs", "-f", f"ref=refs/tags/{tag}", "-f", f"sha={env['SHA']}")
    api("api", "-X", "PATCH", f"repos/{repo}/releases/{release}", "-f", f"tag_name={tag}",
        "-F", "draft=false", "-F", "prerelease=true", "-f", "make_latest=false")


def remove_dated(env, tags, api):
    """Delete the dated nightlies under tags; one that is a full release stays."""
    repo = env["REPO"]
    for tag in tags:
        release = get(api, f"repos/{repo}/releases/tags/{tag}")
        if release and not release["prerelease"]:
            continue
        if release:
            api("api", "-X", "DELETE", f"repos/{repo}/releases/{release['id']}")
        api("api", "-X", "DELETE", f"repos/{repo}/git/refs/tags/{tag}")


def publish(env, api=gh):
    """Replace the tag's prerelease, or the dated ones, with one holding the assets."""
    repo, work = env["REPO"], Path(env["RUNNER_TEMP"])
    before = dated_tags(env, api) if env.get("DATED") == "true" else {}
    tag = next_dated_tag(env, before) if env.get("DATED") == "true" else env["TAG"]
    assets = collect(env["ASSETS_DIR"])
    if assets and env.get("CHECKSUMS") == "true":
        sums = work / "SHA256SUMS.txt"
        sums.write_text(checksums(assets), encoding="utf-8")
        assets.append(sums)
    old = get(api, f"repos/{repo}/releases/tags/{tag}")
    if old and not old["prerelease"]:
        raise Failure(f"{tag} is a full release, which a nightly must not replace")
    latest = get(api, f"repos/{repo}/releases/latest")
    notes = work / "nightly-notes.md"
    notes.write_text(render_notes({**env, "TAG": tag}, latest and latest["tag_name"]), encoding="utf-8")
    draft = f"{tag}-{env['RUN']}"
    create = ["release", "create", draft, "--repo", repo, "--draft", "--prerelease", "--target", env["SHA"],
              "--title", f"{env['TITLE']} {env['TAG']} ({env['DATE']}, {env['SHA'][:7]})",
              "--notes-file", str(notes), *map(str, assets)]
    if env.get("DRY_RUN") == "true":
        print(f"Dry run: would run\n  gh {shlex.join(create)}\nand publish it as {tag}")
        return
    try:
        api(*create)
        swap(env, tag, old, draft, api)
    except subprocess.CalledProcessError:
        discard(env, tag, draft, api)
        raise
    remove_dated(env, before, api)
    print(f"Published {len(assets)} files as {tag}")


def discard(env, tag, draft, api):
    """Delete the draft and a tag left without a release, which check would take for a nightly."""
    repo = env["REPO"]
    try:
        api("release", "delete", draft, "--repo", repo, "--yes")
    except subprocess.CalledProcessError:
        print(f"No draft {draft} to delete")
    try:
        ref = get(api, f"repos/{repo}/git/ref/tags/{tag}")
        if ref and ref["object"]["sha"] == env["SHA"] and not get(api, f"repos/{repo}/releases/tags/{tag}"):
            api("api", "-X", "DELETE", f"repos/{repo}/git/refs/tags/{tag}")
    except subprocess.CalledProcessError:
        print(f"Unable to check for a tag {tag} left behind")


def main(argv=None, env=None, api=gh):
    """Run the command argv names; returns the exit code."""
    argv = sys.argv[1:] if argv is None else argv
    today = datetime.datetime.now(datetime.timezone.utc).date().isoformat()
    env = {"DATE": today, **(os.environ if env is None else env)}
    try:
        {"check": check, "publish": publish}[argv[0]](env, api)
    except Failure as error:
        print(f"::error::{error}")
        return 1
    except subprocess.CalledProcessError as error:
        print(f"::error::gh {' '.join(error.cmd[1:4])} failed: {error.stderr.strip()}")
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
