"""update_tool_versions.py, with every registry's answers stood in for."""

import datetime
import hashlib
import json

import pytest

from script_helpers import load_script

tools = load_script("scripts/update_tool_versions.py")

NOW = datetime.datetime(2026, 11, 20, tzinfo=datetime.timezone.utc)
SETTLED, FRESH = "2026-11-13T00:00:00Z", "2026-11-14T00:00:00Z"
GITHUB_URL = tools.RELEASES.format(repository=tools.CCACHE)
INDEX = json.dumps({"manifests": [{"digest": "sha256:image"}, {"digest": "sha256:attestation"}]}).encode()
INDEX_DIGEST = "sha256:" + hashlib.sha256(INDEX).hexdigest()


def feed(*entries, next_url=None):
    """A page of the Chocolatey feed listing (version, published, is_prerelease) entries."""
    listed = "".join(
        f"""<entry><m:properties><d:Version>{version}</d:Version><d:Published>{published}</d:Published>
        <d:IsPrerelease m:type="Edm.Boolean">{"true" if prerelease else "false"}</d:IsPrerelease>
        </m:properties></entry>""" for version, published, prerelease in entries)
    link = f'<link rel="next" href="{next_url}" />' if next_url else ""
    return f"""<?xml version="1.0" encoding="utf-8"?>
    <feed xmlns="http://www.w3.org/2005/Atom"
          xmlns:d="http://schemas.microsoft.com/ado/2007/08/dataservices"
          xmlns:m="http://schemas.microsoft.com/ado/2007/08/dataservices/metadata">
      <link rel="self" href="x" />{link}{listed}</feed>""".encode()


def release(tag, published=SETTLED, assets=(), **flags):
    """One release as GitHub's API lists it, each asset's sha256 being its own name."""
    return {"tag_name": tag, "published_at": published, "prerelease": False, "draft": False, "html_url": f"https://notes/{tag}",
            "assets": [{"name": name, "digest": f"sha256:{name}", "browser_download_url": f"https://files/{name}"}
                       for name in assets], **flags}


def ccache_release(version, published=SETTLED, **flags):
    names = [name.format(version=version) for name in tools.CCACHE_ASSETS.values()]
    return release(f"v{version}", published, names, **flags)


@pytest.fixture
def pins():
    return {"ccache": {"version": "4.9.1", "sha256": {"X64": "a", "ARM64": "b"}},
            "classic-mac": f"ghcr.io/autc04/retro68:latest@{INDEX_DIGEST}",
            "devkitpro": {"switch": "devkitpro/devkita64:20251231@sha256:old"},
            "inno-setup": "6.7.1",
            "linux-image": {"ubuntu-22.04": "buildpack-deps:jammy-scm@sha256:old"},
            "openorbis": {"0.5.4": {"url": "u", "sha256": "s", "llvm": "18"}}}


@pytest.fixture
def pages():
    """Registries with nothing newer than pins."""
    return {
        tools.FEED: feed(("6.7.1", SETTLED, False)),
        GITHUB_URL: [ccache_release("4.9.1")],
        tools.RELEASES.format(repository=tools.OPENORBIS): [release("v0.5.4")],
        tools.DEVKITPRO_TAGS.format(image="devkitpro/devkita64"): {"results": [
            {"name": "latest", "last_updated": SETTLED, "digest": "sha256:old"},
            {"name": "20251231", "last_updated": SETTLED, "digest": "sha256:old"},
            {"name": "20190101", "last_updated": SETTLED}]},
        tools.HUB_TAG.format(image="buildpack-deps", tag="jammy-scm"): {"digest": "sha256:old", "last_updated": SETTLED},
        f"{tools.GHCR}manifests/latest": INDEX,
        f"{tools.GHCR}manifests/sha256:image": {"config": {"digest": "sha256:config"}},
        f"{tools.GHCR}blobs/sha256:config": {"created": "2026-11-01T18:51:22.123456789Z"},
    }


@pytest.fixture
def update(tmp_path, pins, pages):
    """Run main over pins and pages: the pins it leaves, and its notes."""
    def run(env=None):
        path, notes = tmp_path / "pins.json", tmp_path / "notes.md"
        path.write_text(json.dumps(pins))

        def get(url):
            page = pages[url]
            return page if isinstance(page, bytes) else json.dumps(page).encode()

        assert tools.main({"NOTES_FILE": str(notes)} if env is None else env, get, path, NOW) == 0
        return json.loads(path.read_text()), notes.read_text() if notes.exists() else None
    return run


def test_nothing_newer_changes_nothing(update, pins, capsys):
    assert update() == (pins, "")
    assert capsys.readouterr().out == "Every tool is at its newest release\n"


def test_notes_are_printed_without_a_file_for_them(update, pages, capsys):
    pages[GITHUB_URL] = [ccache_release("4.10")]
    assert update(env={})[1] is None
    assert capsys.readouterr().out == "- **ccache** 4.9.1 → 4.10 ([changes](https://notes/v4.10))\n"


def test_ccache_moves_with_the_sha256_of_each_build(update, pages):
    # By number, not as text: 4.10 is after 4.9.1
    pages[GITHUB_URL] = [ccache_release("4.9.2"), ccache_release("4.10")]
    pins, _ = update()
    assert pins["ccache"] == {"version": "4.10", "sha256": {"X64": "ccache-4.10-windows-x86_64.zip",
                                                            "ARM64": "ccache-4.10-windows-aarch64.zip"}}


@pytest.mark.parametrize("entry", [
    ccache_release("5.0", FRESH), ccache_release("5.0", prerelease=True), ccache_release("5.0", draft=True),
])
def test_a_release_that_is_new_or_unfinished_waits(update, pins, pages, entry):
    pages[GITHUB_URL] = [entry]
    assert update() == (pins, "")


def test_a_ccache_release_missing_a_build_fails(update, pages):
    pages[GITHUB_URL] = [release("v5.0", assets=["ccache-5.0-windows-x86_64.zip"])]
    with pytest.raises(ValueError, match="ccache 5.0 has no ccache-5.0-windows-aarch64.zip"):
        update()


def test_an_asset_without_a_sha256_fails(update, pages):
    entry = ccache_release("5.0")
    entry["assets"][0]["digest"] = None
    pages[GITHUB_URL] = [entry]
    with pytest.raises(ValueError, match="GitHub gives no sha256 for ccache-5.0-windows-x86_64.zip"):
        update()


def test_inno_setup_moves_to_the_newest_settled_version_on_any_page(update, pages):
    pages[tools.FEED] = feed(("6.9.0", SETTLED, False), ("6.12.0", FRESH, False), ("7.0.0-beta1", SETTLED, True),
                             next_url="page2")
    pages["page2"] = feed(("6.10.0", SETTLED, False), ("6.11.0", "1900-01-01T00:00:00", False))
    pins, notes = update()
    assert pins["inno-setup"] == "6.10.0"
    assert notes == f"- **Inno Setup** 6.7.1 → 6.10.0 ([changes]({tools.INNO_NOTES}))\n"


def test_a_feed_without_a_stable_version_fails(update, pages):
    pages[tools.FEED] = feed(("7.0.0-rc1", SETTLED, True))
    with pytest.raises(ValueError, match="no stable innosetup"):
        update()


def test_openorbis_is_added_beside_the_release_pinned(update, pages):
    pages[tools.RELEASES.format(repository=tools.OPENORBIS)] = [
        release("v0.6.0", assets=["samples-elf-llvm-20.zip", "toolchain-llvm-20.tar.gz"])]
    pins, _ = update()
    assert list(pins["openorbis"]) == ["0.5.4", "0.6.0"]
    assert pins["openorbis"]["0.6.0"] == {"url": "https://files/toolchain-llvm-20.tar.gz",
                                          "sha256": "toolchain-llvm-20.tar.gz", "llvm": "20"}


@pytest.mark.parametrize("assets", [[], ["toolchain-llvm-19.tar.gz", "toolchain-llvm-20.tar.gz"]])
def test_an_openorbis_release_without_one_toolchain_fails(update, pages, assets):
    pages[tools.RELEASES.format(repository=tools.OPENORBIS)] = [release("v0.6.0", assets=assets)]
    with pytest.raises(ValueError, match="OpenOrbis 0.6.0 does not have one"):
        update()


def test_devkitpro_moves_to_the_newest_settled_dated_tag(update, pages):
    pages[tools.DEVKITPRO_TAGS.format(image="devkitpro/devkita64")]["results"] += [
        {"name": "20260219", "last_updated": SETTLED, "digest": "sha256:new"},
        {"name": "20261114", "last_updated": FRESH, "digest": "sha256:fresh"}]
    assert update()[0]["devkitpro"] == {"switch": "devkitpro/devkita64:20260219@sha256:new"}


@pytest.mark.parametrize("built, digest", [(SETTLED, "new"), (FRESH, "old")])
def test_a_linux_image_moves_once_its_rebuild_has_settled(update, pages, built, digest):
    pages[tools.HUB_TAG.format(image="buildpack-deps", tag="jammy-scm")] = {"digest": "sha256:new", "last_updated": built}
    assert update()[0]["linux-image"] == {"ubuntu-22.04": f"buildpack-deps:jammy-scm@sha256:{digest}"}


@pytest.mark.parametrize("built, digest", [(SETTLED, INDEX_DIGEST), (FRESH, "sha256:old")])
def test_classic_mac_moves_once_its_rebuild_has_settled(update, pins, pages, built, digest):
    pins["classic-mac"] = "ghcr.io/autc04/retro68:latest@sha256:old"
    pages[f"{tools.GHCR}blobs/sha256:config"] = {"created": built}
    assert update()[0]["classic-mac"] == f"ghcr.io/autc04/retro68:latest@{digest}"


def test_the_real_pins_have_a_sha256_each():
    pins = json.loads(tools.PINS.read_text())
    assert set(pins["ccache"]["sha256"]) == set(tools.CCACHE_ASSETS)
    images = [pins["classic-mac"], *pins["devkitpro"].values(), *pins["linux-image"].values()]
    digests = [image.partition("@sha256:")[2] for image in images]
    digests += [*pins["ccache"]["sha256"].values(), *(entry["sha256"] for entry in pins["openorbis"].values())]
    assert all(len(digest) == 64 for digest in digests)


class Web:
    """Stands in for urlopen: answers every request with one body and keeps the requests."""

    def __init__(self, body):
        self.body, self.requests = body, []

    def __call__(self, request, timeout):
        assert timeout == 30
        self.requests.append(request)
        return self

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def read(self):
        return self.body


def test_fetch_reads_the_url(monkeypatch):
    web = Web(b"body")
    monkeypatch.setattr(tools.urllib.request, "urlopen", web)
    assert tools.fetch("https://example.test") == b"body"
    assert web.requests[0].header_items() == []


@pytest.mark.parametrize("url, token, sent", [
    (GITHUB_URL, "s3cret", {"Authorization": "Bearer s3cret"}),
    (GITHUB_URL, "", {}),
    ("https://example.test", "s3cret", {}),
])
def test_fetch_gives_the_github_token_to_github_alone(monkeypatch, url, token, sent):
    web = Web(b"{}")
    monkeypatch.setattr(tools.urllib.request, "urlopen", web)
    monkeypatch.setenv("GITHUB_TOKEN", token)
    tools.fetch(url)
    assert web.requests[0].unredirected_hdrs == sent


def test_fetch_gives_ghcr_a_token_that_redirects_do_not_get(monkeypatch):
    web = Web(b'{"token": "t0k"}')
    monkeypatch.setattr(tools.urllib.request, "urlopen", web)
    tools.fetch(f"{tools.GHCR}manifests/latest")
    assert [request.full_url for request in web.requests] == [tools.GHCR_TOKEN, f"{tools.GHCR}manifests/latest"]
    manifest = web.requests[-1]
    assert manifest.unredirected_hdrs == {"Authorization": "Bearer t0k"}
    assert manifest.headers == {"Accept": tools.OCI}
