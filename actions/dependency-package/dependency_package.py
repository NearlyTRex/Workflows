"""Keep built dependencies in a public GitHub package: restore, pack or publish them.

A package is an OCI artifact on ghcr.io holding one .tar.gz, under a tag made from the cache key.
Unlike a cache it is never evicted and doesn't count towards the repository's cache limit.

    dependency_package.py restore   unpack the package for KEY into the workspace, if there is one
    dependency_package.py pack      write PATHS to DIRECTORY/TAG.tar.gz, for publish
    dependency_package.py publish   push each .tar.gz in DIRECTORY that isn't published yet

Reads IMAGE (owner/name), KEY, TAG (restore's output, from before the build could change what KEY
hashes), PATHS (one a line), DIRECTORY, SOURCE (the repository's URL), and USERNAME and TOKEN for
publish, from the environment. Restoring is anonymous, so the package must
be public; one that is missing, private or unreachable is a miss, and the build goes on without it.
"""

import base64
import hashlib
import http.client
import json
import os
import re
import sys
import tarfile
import tempfile
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

GHCR = "https://ghcr.io"
MANIFEST = "application/vnd.oci.image.manifest.v1+json"
LAYER = "application/vnd.oci.image.layer.v1.tar+gzip"
ARTIFACT = "application/vnd.nearlytrex.dependencies.v1"
EMPTY = "application/vnd.oci.empty.v1+json"
SUFFIX = ".tar.gz"
CHUNK = 1 << 20
TIMEOUT = 60
# What an unusable registry, an interrupted download or a damaged archive raises
UNUSABLE = (OSError, ValueError, http.client.HTTPException, tarfile.TarError)


def tag_for(key):
    """The key as a tag: at most 128 letters, digits, _, . and -; a longer or changed one ends in its hash."""
    tag = re.sub(r"[^\w.-]", "-", key, flags=re.ASCII).lstrip(".-")
    if tag == key and len(tag) <= 128:
        return tag
    return f"{tag[:111]}-{hashlib.sha256(key.encode()).hexdigest()[:16]}"


def sha256_of(path):
    """The file's digest, as sha256:HEX."""
    digest = hashlib.sha256()
    with open(path, "rb") as file:
        while chunk := file.read(CHUNK):
            digest.update(chunk)
    return f"sha256:{digest.hexdigest()}"


class Registry:
    """One repository of an OCI registry."""

    def __init__(self, image, base=GHCR, token=None):
        """image is owner/name; token is the bearer token, from log_in."""
        self.base = base
        self.url = f"{base}/v2/{image}"
        self.image = image
        self.token = token

    def log_in(self, actions, username=None, password=None):
        """Get a token for actions, such as pull or pull,push; anonymous without a password."""
        query = urllib.parse.urlencode({"service": urllib.parse.urlsplit(self.base).netloc,
                                        "scope": f"repository:{self.image}:{actions}"})
        headers = {}
        if password:
            headers["Authorization"] = f"Basic {base64.b64encode(f'{username}:{password}'.encode()).decode()}"
        with self.request("GET", f"{self.base}/token?{query}", headers=headers) as response:
            self.token = json.load(response)["token"]

    def request(self, method, url, data=None, headers=None):
        """The response to one request, with the token when there is one."""
        request = urllib.request.Request(url, data=data, method=method)
        if self.token:
            headers = {"Authorization": f"Bearer {self.token}", **(headers or {})}
        for name, value in (headers or {}).items():
            # Not on to the storage a blob redirects to, which refuses the token.
            request.add_unredirected_header(name, value)
        return urllib.request.urlopen(request, timeout=TIMEOUT)

    def manifest(self, tag):
        """The manifest under tag, or None when there isn't one."""
        try:
            with self.request("GET", f"{self.url}/manifests/{tag}", headers={"Accept": MANIFEST}) as response:
                return json.load(response)
        except urllib.error.HTTPError as error:
            if error.code == 404:
                return None
            raise

    def download(self, descriptor, path):
        """Write the blob a descriptor names to path, checked against its digest."""
        with self.request("GET", f"{self.url}/blobs/{descriptor['digest']}") as response, open(path, "wb") as out:
            while chunk := response.read(CHUNK):
                out.write(chunk)
        if (found := sha256_of(path)) != descriptor["digest"]:
            raise ValueError(f"the package's archive is {found}, not {descriptor['digest']}")

    def upload(self, path, media_type):
        """Push the file at path as a blob; its descriptor."""
        digest, size = sha256_of(path), os.path.getsize(path)
        with self.request("POST", f"{self.url}/blobs/uploads/", data=b"") as response:
            location = urllib.parse.urljoin(self.url, response.headers["Location"])
        separator = "&" if urllib.parse.urlsplit(location).query else "?"
        with open(path, "rb") as file:
            self.request("PUT", f"{location}{separator}digest={urllib.parse.quote(digest)}", data=file,
                         headers={"Content-Type": "application/octet-stream", "Content-Length": str(size)}).close()
        return {"mediaType": media_type, "digest": digest, "size": size}

    def publish(self, tag, archive, source):
        """Push archive as the package under tag, linked to the source repository."""
        with tempfile.TemporaryDirectory() as scratch:
            config = Path(scratch) / "config.json"
            config.write_bytes(b"{}")
            manifest = {
                "schemaVersion": 2, "mediaType": MANIFEST, "artifactType": ARTIFACT,
                "config": self.upload(config, EMPTY), "layers": [self.upload(archive, LAYER)],
                "annotations": {"org.opencontainers.image.source": source},
            }
        self.request("PUT", f"{self.url}/manifests/{tag}", data=json.dumps(manifest).encode(),
                     headers={"Content-Type": MANIFEST}).close()


def paths_in(text, root):
    """The paths listed one a line, each checked to be inside root, where restore puts them back."""
    paths = [line.strip() for line in text.splitlines() if line.strip()]
    for path in paths:
        if not (root / path).resolve().is_relative_to(root.resolve()) or (root / path).resolve() == root.resolve():
            raise ValueError(f"{path} is not a path inside the workspace, which is all a dependency package can hold")
    return paths


def pack(paths, archive, root):
    """Write the paths under root to a .tar.gz, file times included, as a build compares them."""
    archive.parent.mkdir(parents=True, exist_ok=True)
    with tarfile.open(archive, "w:gz", compresslevel=6) as tar:
        for path in paths:
            tar.add(root / path, arcname=Path(path).as_posix())


def unpack(archive, root):
    """Extract an archive under root, refusing entries that would land outside it."""
    if not hasattr(tarfile, "tar_filter"):
        raise ValueError(f"Python {sys.version.split()[0]} can't check an archive's paths as it unpacks one")
    with tarfile.open(archive, "r:gz") as tar:
        tar.extractall(root, filter="tar")


def restore(registry, tag, root):
    """Unpack the package under tag into root; whether there was one."""
    registry.log_in("pull")
    manifest = registry.manifest(tag)
    if manifest is None:
        return False
    with tempfile.TemporaryDirectory() as scratch:
        archive = Path(scratch) / "package.tar.gz"
        registry.download(manifest["layers"][0], archive)
        unpack(archive, root)
    return True


def run_restore(env, registry, root):
    """Restore, and set the outputs hit and tag; a registry that can't be used is a miss."""
    tag = tag_for(env["KEY"])
    try:
        hit = restore(registry, tag, root)
        print(f"{registry.image}:{tag} {'restored' if hit else 'is not published yet'}")
    except UNUSABLE as error:
        hit = False
        print(f"::notice title=No dependency package::{registry.image} could not be used, so the dependencies "
              f"are built or come from the cache: {error}. A new package is private until it is made public.")
    with open(env["GITHUB_OUTPUT"], "a", encoding="utf-8") as out:
        out.write(f"hit={'true' if hit else 'false'}\ntag={tag}\n")


def run_pack(env, root):
    """Pack PATHS for publish, under the tag restore looked for."""
    archive = Path(env["DIRECTORY"]) / f"{env['TAG']}{SUFFIX}"
    pack(paths_in(env["PATHS"], root), archive, root)
    print(f"{archive.name}: {archive.stat().st_size / 1e6:.1f} MB")


def run_publish(env, registry):
    """Push every archive in DIRECTORY whose tag has no package yet."""
    archives = sorted(Path(env["DIRECTORY"]).glob(f"*{SUFFIX}"))
    if not archives:
        print("Every build found its dependency package, so there is nothing to publish")
        return
    registry.log_in("pull,push", env["USERNAME"], env["TOKEN"])
    for archive in archives:
        tag = archive.name.removesuffix(SUFFIX)
        if registry.manifest(tag):
            print(f"{registry.image}:{tag} is already published")
            continue
        registry.publish(tag, archive, env["SOURCE"])
        print(f"{registry.image}:{tag} published")


def main(argv=None, env=None, registry=None):
    """Run the command named in argv."""
    command, = sys.argv[1:] if argv is None else argv
    env = os.environ if env is None else env
    root = Path.cwd()
    if command == "pack":
        run_pack(env, root)
        return 0
    registry = registry or Registry(env["IMAGE"].lower())
    if command == "restore":
        run_restore(env, registry, root)
    else:
        run_publish(env, registry)
    return 0


if __name__ == "__main__":
    sys.exit(main())
