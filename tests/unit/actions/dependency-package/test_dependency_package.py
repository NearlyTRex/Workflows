"""dependency_package.py, against a registry kept in memory."""

import email.message
import hashlib
import io
import json
import tarfile
import urllib.error
import urllib.parse

import pytest

from script_helpers import load_script, written

dependency_package = load_script("actions/dependency-package/dependency_package.py")

IMAGE = "owner/deps"


class Reply(io.BytesIO):
    """A response body, with headers."""

    def __init__(self, body=b"", **headers):
        super().__init__(body)
        self.headers = headers


class FakeRegistry:
    """Answers urlopen as a registry would, keeping blobs and manifests."""

    def __init__(self, upload_url="/upload/1?state=x"):
        self.blobs, self.manifests, self.logins = {}, {}, []
        self.upload_url = upload_url

    def __call__(self, request, timeout):
        assert timeout
        url = urllib.parse.urlsplit(request.full_url)
        if url.path == "/token":
            self.logins.append((urllib.parse.parse_qs(url.query)["scope"], request.get_header("Authorization")))
            return Reply(b'{"token": "t0ken"}')
        assert request.get_header("Authorization") == "Bearer t0ken"
        return getattr(self, request.get_method().lower())(request, url)

    def get(self, request, url):
        store = self.manifests if "/manifests/" in url.path else self.blobs
        name = url.path.rsplit("/", 1)[1]
        if name not in store:
            raise urllib.error.HTTPError(request.full_url, 404, "Not Found", email.message.Message(), None)
        return Reply(store[name])

    def post(self, _request, _url):
        return Reply(Location=self.upload_url)

    def put(self, request, url):
        if "/manifests/" in url.path:
            self.manifests[url.path.rsplit("/", 1)[1]] = request.data
            return Reply()
        body = request.data.read()
        digest, = urllib.parse.parse_qs(url.query)["digest"]
        assert digest == f"sha256:{hashlib.sha256(body).hexdigest()}"
        assert request.get_header("Content-length") == str(len(body))
        self.blobs[digest] = body
        return Reply()


@pytest.fixture
def registry(monkeypatch):
    fake = FakeRegistry()
    monkeypatch.setattr(dependency_package.urllib.request, "urlopen", fake)
    return fake


@pytest.fixture
def workspace(tmp_path, monkeypatch):
    """A workspace with built dependencies in it, as the current directory."""
    root = tmp_path / "workspace"
    library = root / "build" / "deps" / "lib.a"
    library.parent.mkdir(parents=True)
    library.write_bytes(b"library")
    monkeypatch.chdir(root)
    return root


@pytest.fixture
def env(tmp_path):
    return {"IMAGE": "Owner/deps", "KEY": "cpp-build-Linux-app-0123", "TAG": "cpp-build-Linux-app-0123",
            "PATHS": "\nbuild/deps\n", "DIRECTORY": str(tmp_path / "packages"),
            "SOURCE": "https://github.com/owner/repo", "USERNAME": "me", "TOKEN": "secret",
            "GITHUB_OUTPUT": str(tmp_path / "output")}


def publish(env):
    """Pack the workspace's dependencies and publish them."""
    dependency_package.main(["pack"], env)
    dependency_package.main(["publish"], env)


@pytest.mark.parametrize("key,tag", [
    ("cpp-build-Linux-app-0123", "cpp-build-Linux-app-0123"),
    ("a b/c", "a-b-c-" + hashlib.sha256(b"a b/c").hexdigest()[:16]),
    ("x" * 129, "x" * 111 + "-" + hashlib.sha256(b"x" * 129).hexdigest()[:16]),
])
def test_a_key_becomes_a_valid_tag(key, tag):
    assert dependency_package.tag_for(key) == tag
    assert dependency_package.tag_for(tag) == tag


def test_what_is_published_is_restored_with_its_times(registry, workspace, env, tmp_path, monkeypatch, capsys):
    before = (workspace / "build/deps/lib.a").stat().st_mtime
    publish(env)
    elsewhere = tmp_path / "elsewhere"
    elsewhere.mkdir()
    monkeypatch.chdir(elsewhere)
    assert dependency_package.main(["restore"], env) == 0
    restored = elsewhere / "build/deps/lib.a"
    assert restored.read_bytes() == b"library"
    assert restored.stat().st_mtime == pytest.approx(before, abs=1e-5)
    assert written(tmp_path / "output") == {"hit": "true", "tag": env["TAG"]}
    assert f"{IMAGE}:{env['TAG']} restored" in capsys.readouterr().out


def test_only_publishing_logs_in(registry, workspace, env):
    publish(env)
    dependency_package.main(["restore"], env)
    assert registry.logins == [([f"repository:{IMAGE}:pull,push"], "Basic bWU6c2VjcmV0"),
                               ([f"repository:{IMAGE}:pull"], None)]


def test_the_package_names_its_repository(registry, workspace, env):
    publish(env)
    manifest = json.loads(registry.manifests[env["TAG"]])
    assert manifest["annotations"] == {"org.opencontainers.image.source": env["SOURCE"]}
    assert {manifest["config"]["digest"], manifest["layers"][0]["digest"]} == set(registry.blobs)


def test_an_upload_address_without_a_query(registry, workspace, env):
    registry.upload_url = "/upload/1"
    publish(env)
    assert list(registry.manifests) == [env["TAG"]]


def test_a_published_package_is_left_alone(registry, workspace, env, capsys):
    publish(env)
    registry.manifests[env["TAG"]] = first = b'{"first": true}'
    dependency_package.main(["publish"], env)
    assert registry.manifests[env["TAG"]] == first
    assert "is already published" in capsys.readouterr().out


def test_nothing_to_publish(registry, env, capsys):
    dependency_package.main(["publish"], env)
    assert not registry.logins
    assert "nothing to publish" in capsys.readouterr().out


def test_a_package_not_published_yet_is_a_miss(registry, workspace, env, tmp_path, capsys):
    dependency_package.main(["restore"], env)
    assert written(tmp_path / "output")["hit"] == "false"
    assert "is not published yet" in capsys.readouterr().out


def test_a_registry_that_refuses_is_a_miss(workspace, env, tmp_path, monkeypatch, capsys):
    def refuse(request, timeout):
        raise urllib.error.HTTPError(request.full_url, 403, f"Forbidden for {timeout}", email.message.Message(), None)

    monkeypatch.setattr(dependency_package.urllib.request, "urlopen", refuse)
    dependency_package.main(["restore"], env)
    assert written(tmp_path / "output")["hit"] == "false"
    assert "::notice title=No dependency package::" in capsys.readouterr().out


def test_only_a_missing_manifest_is_none(monkeypatch):
    def fail(request, timeout):
        raise urllib.error.HTTPError(request.full_url, 500, f"Broken for {timeout}", email.message.Message(), None)

    monkeypatch.setattr(dependency_package.urllib.request, "urlopen", fail)
    with pytest.raises(urllib.error.HTTPError, match="500"):
        dependency_package.Registry(IMAGE).manifest("tag")


def test_a_damaged_download_is_a_miss(registry, workspace, env, tmp_path, capsys):
    publish(env)
    layer = json.loads(registry.manifests[env["TAG"]])["layers"][0]["digest"]
    registry.blobs[layer] = b"damaged"
    dependency_package.main(["restore"], env)
    assert written(tmp_path / "output")["hit"] == "false"
    assert f"not {layer}" in capsys.readouterr().out


def test_nothing_lands_outside_the_workspace(tmp_path):
    archive = tmp_path / "bad.tar.gz"
    with tarfile.open(archive, "w:gz") as tar:
        tar.addfile(tarfile.TarInfo("../outside"))
    root = tmp_path / "root"
    root.mkdir()
    with pytest.raises(tarfile.TarError):
        dependency_package.unpack(archive, root)
    assert not (tmp_path / "outside").exists()


def test_a_python_that_cannot_check_paths_does_not_unpack(tmp_path, monkeypatch):
    monkeypatch.delattr(dependency_package.tarfile, "tar_filter")
    with pytest.raises(ValueError, match="can't check an archive's paths"):
        dependency_package.unpack(tmp_path / "any.tar.gz", tmp_path)


@pytest.mark.parametrize("path", ["../elsewhere", "/etc", "."])
def test_only_paths_inside_the_workspace_are_packed(workspace, env, path):
    with pytest.raises(ValueError, match="not a path inside the workspace"):
        dependency_package.main(["pack"], {**env, "PATHS": path})


def test_the_command_and_settings_come_from_the_process(workspace, env, tmp_path, monkeypatch):
    for name, value in env.items():
        monkeypatch.setenv(name, value)
    monkeypatch.setattr(dependency_package.sys, "argv", ["dependency_package.py", "pack"])
    assert dependency_package.main() == 0
    assert [path.name for path in (tmp_path / "packages").iterdir()] == [f"{env['TAG']}.tar.gz"]
