"""Move the tool versions Dependabot can't track to their newest releases.

They are pinned in actions/shared/tool-versions.json: ccache's Windows build, Inno Setup, the
OpenOrbis SDK, and the images behind cpp-build's devkitpro, linux-image and classic-mac inputs.
Each moves to the newest release at least a week old, as Dependabot's cooldown does, so one that
is broken or compromised can be caught first. self-tool-versions.yml runs this every week and
opens a pull request with what it changed.

Usage:
    update_tool_versions.py

NOTES_FILE, when set, gets what changed as Markdown. GITHUB_TOKEN, when set, is what GitHub is
asked with: without one it limits how often an address may ask, and a GitHub runner shares its
address with others.
"""

import datetime
import hashlib
import json
import os
import re
import sys
import urllib.request
import xml.etree.ElementTree as ET
from collections import namedtuple
from pathlib import Path

PINS = Path(__file__).resolve().parent.parent / "actions" / "shared" / "tool-versions.json"
SETTLE = datetime.timedelta(days=7)

# One pin that moved, with where its changes are described
Update = namedtuple("Update", "name old new url")

FEED = "https://community.chocolatey.org/api/v2/FindPackagesById()?id='innosetup'"
INNO_NOTES = "https://jrsoftware.org/files/is6-whatsnew.htm"
GITHUB_API = "https://api.github.com/"
RELEASES = GITHUB_API + "repos/{repository}/releases?per_page=30"
CCACHE = "ccache/ccache"
CCACHE_ASSETS = {"X64": "ccache-{version}-windows-x86_64.zip", "ARM64": "ccache-{version}-windows-aarch64.zip"}
OPENORBIS = "OpenOrbis/OpenOrbis-PS4-Toolchain"
# The LLVM release it was built with is only in the name
OPENORBIS_ASSET = re.compile(r"toolchain-llvm-(\d+)\.tar\.gz")
# devkitPro tags each image build with its date, and moves latest along.
DEVKITPRO_TAGS = "https://hub.docker.com/v2/repositories/{image}/tags?page_size=100&ordering=last_updated"
# linux-image's images are buildpack-deps tags, which Docker rebuilds in place for each security update.
HUB_TAG = "https://hub.docker.com/v2/repositories/library/{image}/tags/{tag}"
# classic-mac's image has no tag but latest, rebuilt for each change.
GHCR = "https://ghcr.io/v2/autc04/retro68/"
GHCR_TOKEN = "https://ghcr.io/token?scope=repository:autc04/retro68:pull"
OCI = ", ".join(f"application/vnd.oci.image.{kind}.v1+json" for kind in ("index", "manifest"))

ATOM = "{http://www.w3.org/2005/Atom}"
DATA = "{http://schemas.microsoft.com/ado/2007/08/dataservices}"
META = "{http://schemas.microsoft.com/ado/2007/08/dataservices/metadata}"


def fetch(url):
    """The body at url, waiting up to 30 seconds for it; GHCR's with the anonymous token it wants,
    and GitHub's with GITHUB_TOKEN."""
    request = urllib.request.Request(url)
    if url.startswith(GHCR):
        token = json.loads(fetch(GHCR_TOKEN))["token"]
        request.add_header("Accept", OCI)
        # Not on to the storage a blob redirects to, which refuses it.
        request.add_unredirected_header("Authorization", f"Bearer {token}")
    elif url.startswith(GITHUB_API) and os.environ.get("GITHUB_TOKEN"):
        request.add_unredirected_header("Authorization", f"Bearer {os.environ['GITHUB_TOKEN']}")
    with urllib.request.urlopen(request, timeout=30) as response:
        return response.read()


def version_key(version):
    """The version's numbers as a tuple, to compare by."""
    return tuple(int(part) for part in re.findall(r"\d+", version))


def parse_time(text):
    """A UTC time as the registries write it, to the second: some give nanoseconds, too fine to parse."""
    return datetime.datetime.fromisoformat(text[:19]).replace(tzinfo=datetime.timezone.utc)


def parse_feed(xml):
    """The (version, published) pairs of the stable releases on one feed page, and the next page's URL."""
    root = ET.fromstring(xml)
    found = []
    for entry in root.iter(f"{ATOM}entry"):
        fields = {name: entry.findtext(f"{META}properties/{DATA}{name}") or ""
                  for name in ("Version", "Published", "IsPrerelease")}
        published = parse_time(fields["Published"])
        # Chocolatey dates a package it has withdrawn 1900
        if fields["IsPrerelease"] != "true" and published.year > 1900:
            found.append((fields["Version"], published))
    following = next((link.get("href") for link in root.findall(f"{ATOM}link") if link.get("rel") == "next"),
                     None)
    return found, following


def update_inno_setup(pins, get, before):
    """Move Inno Setup to the newest stable version on every page of the Chocolatey feed."""
    old, url, stable = pins["inno-setup"], FEED, []
    while url:
        found, url = parse_feed(get(url))
        stable += found
    if not stable:
        raise ValueError("the Chocolatey feed listed no stable innosetup release")
    new = max([old, *(version for version, published in stable if published <= before)], key=version_key)
    pins["inno-setup"] = new
    return [Update("Inno Setup", old, new, INNO_NOTES)]


def newest_release(repository, current, get, before):
    """The newest settled release on GitHub after current, as its version and the API's entry; None if none."""
    found = [(entry["tag_name"].removeprefix("v"), entry)
             for entry in json.loads(get(RELEASES.format(repository=repository)))
             if not entry["prerelease"] and not entry["draft"] and parse_time(entry["published_at"]) <= before]
    newer = [(version, entry) for version, entry in found if version_key(version) > version_key(current)]
    return max(newer, key=lambda pair: version_key(pair[0]), default=None)


def asset_digest(asset):
    """The sha256 GitHub gives for a release asset; ValueError without one, as it could not be checked."""
    algorithm, _, digest = (asset.get("digest") or "").partition(":")
    if algorithm != "sha256":
        raise ValueError(f"GitHub gives no sha256 for {asset['name']}")
    return digest


def update_ccache(pins, get, before):
    """Move ccache to its newest release, with the sha256 of each Windows build."""
    old = pins["ccache"]["version"]
    if (newest := newest_release(CCACHE, old, get, before)) is None:
        return []
    version, release = newest
    assets = {asset["name"]: asset for asset in release["assets"]}
    names = {arch: name.format(version=version) for arch, name in CCACHE_ASSETS.items()}
    if missing := [name for name in names.values() if name not in assets]:
        raise ValueError(f"ccache {version} has no {' or '.join(missing)}")
    pins["ccache"] = {"version": version, "sha256": {arch: asset_digest(assets[name]) for arch, name in names.items()}}
    return [Update("ccache", old, version, release["html_url"])]


def update_openorbis(pins, get, before):
    """Add the newest OpenOrbis release beside the ones pinned, since callers name the one they build with."""
    old = max(pins["openorbis"], key=version_key)
    if (newest := newest_release(OPENORBIS, old, get, before)) is None:
        return []
    version, release = newest
    found = [(asset, match.group(1)) for asset in release["assets"]
             if (match := OPENORBIS_ASSET.fullmatch(asset["name"]))]
    if len(found) != 1:
        raise ValueError(f"OpenOrbis {version} does not have one toolchain-llvm-N.tar.gz")
    [(asset, llvm)] = found
    pins["openorbis"][version] = {"url": asset["browser_download_url"], "sha256": asset_digest(asset), "llvm": llvm}
    return [Update("OpenOrbis (added)", old, version, release["html_url"])]


def update_devkitpro(pins, get, before):
    """Move each devkitPro image to its newest dated tag."""
    updates = []
    for platform, pinned in pins["devkitpro"].items():
        image, _, rest = pinned.partition(":")
        old = rest.partition("@")[0]
        tags = {tag["name"]: tag for tag in json.loads(get(DEVKITPRO_TAGS.format(image=image)))["results"]
                if re.fullmatch(r"\d{8}", tag["name"]) and parse_time(tag["last_updated"]) <= before}
        new = max([old, *tags])
        if new != old:
            pins["devkitpro"][platform] = f"{image}:{new}@{tags[new]['digest']}"
        updates.append(Update(image, old, new, f"https://hub.docker.com/r/{image}/tags"))
    return updates


def moved_digest(name, pinned, newest, url):
    """The pin of a tag rebuilt in place, moved to its newest digest, and the update that is."""
    tag, _, old = pinned.partition("@")
    return f"{tag}@{newest}", Update(f"{name} ({tag})", old[:19], newest[:19], url)


def update_linux_images(pins, get, before):
    """Move each linux-image to its tag's current build, once that has settled."""
    updates = []
    for name, pinned in pins["linux-image"].items():
        image, _, tag = pinned.partition("@")[0].partition(":")
        found = json.loads(get(HUB_TAG.format(image=image, tag=tag)))
        if parse_time(found["last_updated"]) <= before:
            pins["linux-image"][name], update = moved_digest(
                f"linux-image {name}", pinned, found["digest"], f"https://hub.docker.com/_/{image}")
            updates.append(update)
    return updates


def update_classic_mac(pins, get, before):
    """Move classic-mac to Retro68's current build, once that has settled."""
    index = get(f"{GHCR}manifests/latest")
    image = json.loads(get(f"{GHCR}manifests/{json.loads(index)['manifests'][0]['digest']}"))
    built = json.loads(get(f"{GHCR}blobs/{image['config']['digest']}"))["created"]
    if parse_time(built) > before:
        return []
    # A digest is the sha256 of the manifest as served
    pins["classic-mac"], update = moved_digest(
        "classic-mac", pins["classic-mac"], f"sha256:{hashlib.sha256(index).hexdigest()}",
        "https://github.com/autc04/Retro68/commits")
    return [update]


UPDATERS = (update_ccache, update_inno_setup, update_openorbis, update_devkitpro, update_linux_images,
            update_classic_mac)


def main(env=None, get=fetch, path=PINS, now=None):
    """Move every pin that has a newer release, and note each one."""
    env = os.environ if env is None else env
    before = (now or datetime.datetime.now(datetime.timezone.utc)) - SETTLE
    pins = json.loads(path.read_text(encoding="utf-8"))
    updates = [update for updater in UPDATERS for update in updater(pins, get, before) if update.new != update.old]
    path.write_text(json.dumps(pins, indent=2) + "\n", encoding="utf-8")
    notes = "".join(f"- **{name}** {old} → {new} ([changes]({url}))\n" for name, old, new, url in updates)
    print(notes or "Every tool is at its newest release", end="" if notes else "\n")
    if env.get("NOTES_FILE"):
        Path(env["NOTES_FILE"]).write_text(notes, encoding="utf-8")
    return 0


if __name__ == "__main__":
    sys.exit(main())
