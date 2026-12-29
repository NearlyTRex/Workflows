"""download.py, with the server's answers stood in for."""

import hashlib
import http.client
import io
import ssl
import urllib.error

import pytest

from script_helpers import load_script

download = load_script("actions/shared/download.py")

URL = "https://example.test/tool.zip"


class Response(io.BytesIO):
    """An answer of body; length is what the server still owed when it closed the connection."""

    def __init__(self, body, length=0):
        super().__init__(body)
        self.length = length


def refused(code):
    return urllib.error.HTTPError(URL, code, "Refused", None, None)


@pytest.fixture
def serve(monkeypatch):
    """Answer each request with the next of some responses, raising the exceptions; the requests made."""
    def start(*answers):
        requests, left = [], list(answers)

        def urlopen(request, timeout):
            requests.append((request, timeout))
            answer = left.pop(0)
            if isinstance(answer, Exception):
                raise answer
            return answer

        monkeypatch.setattr(download.urllib.request, "urlopen", urlopen)
        return requests
    return start


def test_a_good_answer_is_fetched_once(serve):
    requests = serve(Response(b"archive"))
    assert download.fetch(URL, {"Accept": "json"}, timeout=60) == b"archive"
    [(request, timeout)] = requests
    assert (request.full_url, request.get_header("Accept"), timeout) == (URL, "json", 60)


@pytest.mark.parametrize("failure", [
    refused(502), refused(503), refused(429),
    urllib.error.URLError(ConnectionRefusedError("refused")),
    ConnectionResetError("reset"), TimeoutError("timed out"),
    http.client.RemoteDisconnected("closed"),
    Response(b"arch", length=3),
])
def test_a_temporary_failure_is_tried_again(serve, capsys, failure):
    waits = []
    serve(failure, Response(b"archive"))
    assert download.fetch(URL, sleep=waits.append) == b"archive"
    assert waits == [5]
    warning = capsys.readouterr().out
    assert warning.startswith(f"::warning::Downloading {URL} failed (") and warning.endswith("retrying in 5s\n")


@pytest.mark.parametrize("failure", [
    refused(404), refused(403),
    urllib.error.URLError(ssl.SSLCertVerificationError("bad certificate")),
])
def test_a_lasting_failure_is_raised_at_once(serve, failure):
    requests = serve(failure)
    with pytest.raises(type(failure)):
        download.fetch(URL, sleep=None)
    assert len(requests) == 1


def test_the_last_failure_is_raised_when_the_tries_run_out(serve):
    waits = []
    requests = serve(*[refused(502) for _ in range(4)])
    with pytest.raises(urllib.error.HTTPError, match="502"):
        download.fetch(URL, sleep=waits.append)
    assert waits == [5, 15, 45] and len(requests) == 4


def test_save_starts_the_file_again_after_a_cut_off_answer(serve, tmp_path, monkeypatch):
    monkeypatch.setattr(download, "PIECE", 4)
    target = tmp_path / "tool.zip"
    serve(Response(b"archive that was c", length=9), Response(b"archive"))
    assert download.save(URL, target, sleep=lambda _: None) == hashlib.sha256(b"archive").hexdigest()
    assert target.read_bytes() == b"archive"
