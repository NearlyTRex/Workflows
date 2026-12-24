"""Check the tool versions Dependabot can't track.

Dependabot has no Chocolatey ecosystem, so the Inno Setup version inno-setup.yml
installs would go stale silently, as would the OpenOrbis release actions/openorbis
pins by sha256 and the devkitPro, linux-image and Retro68 images cpp-build.yml
pins by digest inside an expression. This compares them with the newest stable
Inno Setup on the Chocolatey community feed, the latest OpenOrbis release on
GitHub, the newest dated devkitPro tags on Docker Hub and the current builds of
the buildpack-deps and Retro68 tags, and fails when a newer one is out, so the weekly run says so.

Usage:
    check_tool_versions.py

GITHUB_TOKEN, when set, is what GitHub is asked with: without one it limits how often an address
may ask, and a GitHub runner shares its address with others.
"""

import datetime
import hashlib
import json
import os
import re
import sys
import urllib.request
import xml.etree.ElementTree as ET
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
INNO_WORKFLOW = ROOT / ".github" / "workflows" / "inno-setup.yml"
FEED = "https://community.chocolatey.org/api/v2/FindPackagesById()?id='innosetup'"
OPENORBIS_SCRIPT = ROOT / "actions" / "openorbis" / "install_openorbis.py"
GITHUB_API = "https://api.github.com/"
OPENORBIS_LATEST = f"{GITHUB_API}repos/OpenOrbis/OpenOrbis-PS4-Toolchain/releases/latest"
CPP_BUILD_WORKFLOW = ROOT / ".github" / "workflows" / "cpp-build.yml"
DEVKITPRO_TAGS = "https://hub.docker.com/v2/repositories/devkitpro/{image}/tags?page_size=100&ordering=last_updated"
# devkitPro tags each image build with its date, and moves latest along.
DEVKITPRO_IMAGE = re.compile(r"devkitpro/([\w-]+):(\d{8})@sha256:[0-9a-f]{64}")
# linux-image's images are buildpack-deps tags, which Docker rebuilds in place
# for each security update; a rebuild counts once it is as old as Dependabot's cooldown.
LINUX_IMAGE = re.compile(r'"([\w.-]+)":"buildpack-deps:([\w.-]+)@(sha256:[0-9a-f]{64})"')
BUILDPACK_TAG = "https://hub.docker.com/v2/repositories/library/buildpack-deps/tags/{tag}"
SETTLE = datetime.timedelta(days=7)
# classic-mac's image has no tag but latest, rebuilt for each change.
RETRO68_IMAGE = re.compile(r"ghcr\.io/autc04/retro68:latest@(sha256:[0-9a-f]{64})")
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


def parse_feed(xml):
    """Return the (version, is_prerelease) pairs on one feed page, and the next page's URL."""
    root = ET.fromstring(xml)
    found = []
    for entry in root.iter(f"{ATOM}entry"):
        version = entry.findtext(f"{META}properties/{DATA}Version")
        found.append((version, entry.findtext(f"{META}properties/{DATA}IsPrerelease") == "true"))
    following = next((link.get("href") for link in root.findall(f"{ATOM}link") if link.get("rel") == "next"),
                     None)
    return found, following


def version_key(version):
    """The version's numbers as a tuple, to compare by."""
    return tuple(int(part) for part in re.findall(r"\d+", version))


def latest_stable(get=fetch, url=FEED):
    """The newest stable innosetup version on every page of the Chocolatey feed."""
    stable = []
    while url:
        found, url = parse_feed(get(url))
        stable += [version for version, prerelease in found if not prerelease]
    if not stable:
        raise ValueError("the Chocolatey feed listed no stable innosetup release")
    return max(stable, key=version_key)


def pinned(workflow=INNO_WORKFLOW):
    """The inno-setup-version default inno-setup.yml installs."""
    return re.findall(r'inno-setup-version:.*?default:\s*"([^"]+)"', workflow.read_text(), re.DOTALL)[0]


def pinned_openorbis(script=OPENORBIS_SCRIPT):
    """The newest release install_openorbis.py has a sha256 for."""
    return max(re.findall(r'^    "([\d.]+)": Release\(', script.read_text(), re.MULTILINE), key=version_key)


def latest_openorbis(get=fetch):
    """The version GitHub marks as OpenOrbis's latest release."""
    return json.loads(get(OPENORBIS_LATEST))["tag_name"].removeprefix("v")


def pinned_devkitpro(workflow=CPP_BUILD_WORKFLOW):
    """Each devkitPro image cpp-build.yml pins, as its name and dated tag."""
    return DEVKITPRO_IMAGE.findall(workflow.read_text())


def latest_devkitpro(image, get=fetch):
    """The newest dated tag of devkitpro/image on Docker Hub, and its digest."""
    tags = json.loads(get(DEVKITPRO_TAGS.format(image=image)))["results"]
    newest = max((tag for tag in tags if re.fullmatch(r"\d{8}", tag["name"])), key=lambda tag: tag["name"])
    return newest["name"], newest["digest"]


def pinned_linux_images(workflow=CPP_BUILD_WORKFLOW):
    """Each linux-image name cpp-build.yml maps, with its buildpack-deps tag and digest."""
    return LINUX_IMAGE.findall(workflow.read_text())


def latest_buildpack(tag, get=fetch):
    """The digest buildpack-deps:tag has on Docker Hub now, and when it was built."""
    found = json.loads(get(BUILDPACK_TAG.format(tag=tag)))
    return found["digest"], datetime.datetime.fromisoformat(found["last_updated"].replace("Z", "+00:00"))


def latest_retro68(get=fetch):
    """The digest Retro68's image has on GHCR now, and when it was built."""
    index = get(f"{GHCR}manifests/latest")
    image = json.loads(get(f"{GHCR}manifests/{json.loads(index)['manifests'][0]['digest']}"))
    built = json.loads(get(f"{GHCR}blobs/{image['config']['digest']}"))["created"]
    # A digest is the sha256 of the manifest as served. Its time has nanoseconds, too fine to parse.
    return (f"sha256:{hashlib.sha256(index).hexdigest()}",
            datetime.datetime.fromisoformat(built[:19]).replace(tzinfo=datetime.timezone.utc))


def rebuilt_images(cpp_build, get):
    """Each image pinned from a tag rebuilt in place: its input, tag and digest, and its latest build."""
    for name, tag, digest in pinned_linux_images(cpp_build):
        yield f"linux-image {name}", f"buildpack-deps:{tag}", digest, latest_buildpack(tag, get)
    for digest in RETRO68_IMAGE.findall(cpp_build.read_text()):
        yield "classic-mac", "ghcr.io/autc04/retro68:latest", digest, latest_retro68(get)


def check_rebuilt_images(cpp_build, get, now):
    """A line per rebuilt image, and whether any has a rebuild older than SETTLE to move to."""
    lines, stale = [], False
    for name, tag, digest, (newest, built) in rebuilt_images(cpp_build, get):
        if newest == digest:
            lines.append(f"{name} ({tag}) is current")
        elif now - built >= SETTLE:
            lines.append(f"::error file={cpp_build.relative_to(ROOT)}::{tag} was rebuilt on "
                         f"{built:%Y-%m-%d}. Move cpp-build.yml's {name} to {tag}@{newest}.")
            stale = True
        else:
            lines.append(f"{name} ({tag}) is current until {built + SETTLE:%Y-%m-%d}, when the build of "
                         f"{built:%Y-%m-%d} has settled")
    return lines, stale


def main(get=fetch, workflow=INNO_WORKFLOW, openorbis=OPENORBIS_SCRIPT, cpp_build=CPP_BUILD_WORKFLOW, now=None):
    """Compare each pin with the newest release; 1 when any is behind."""
    checks = [("Inno Setup", pinned(workflow), latest_stable(get), workflow,
               "Update inno-setup.yml's inno-setup-version default."),
              ("OpenOrbis", pinned_openorbis(openorbis), latest_openorbis(get), openorbis,
               "Add it to actions/openorbis's RELEASES with its asset's sha256.")]
    for image, tag in pinned_devkitpro(cpp_build):
        newest, digest = latest_devkitpro(image, get)
        checks.append((f"devkitpro/{image}", tag, newest, cpp_build,
                       f"Move cpp-build.yml's devkitpro image to devkitpro/{image}:{newest}@{digest}."))
    status = 0
    for name, current, newest, file, fix in checks:
        if version_key(newest) > version_key(current):
            print(f"::error file={file.relative_to(ROOT)}::{name} {newest} is out; {current} is pinned. {fix}")
            status = 1
        else:
            print(f"{name} {current} is the newest")
    lines, stale = check_rebuilt_images(cpp_build, get, now or datetime.datetime.now(datetime.timezone.utc))
    for line in lines:
        print(line)
    return 1 if stale else status

if __name__ == "__main__":
    sys.exit(main())
