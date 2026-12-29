"""Downloads for the actions that install tools, tried again when a failure looks temporary.

A module for other actions' scripts to load, not an action. A server error, a dropped or cut-off
response and a timeout say nothing about the file, so each gets a few tries. Any other failure,
such as a 404, a refused request or a bad certificate, is raised at once.
"""

import hashlib
import http.client
import ssl
import time
import urllib.error
import urllib.request
from collections import namedtuple

# A file and the sha256 it must have, for a caller to check what save or fetch gives
Pinned = namedtuple("Pinned", "url sha256")

# Seconds to wait before each further try
WAITS = (5, 15, 45)
# Request timeout, too many requests, and the server errors that pass
TEMPORARY = (408, 429, 500, 502, 503, 504)
PIECE = 1 << 20


def is_temporary(error):
    """Whether a failed download is worth another try."""
    if isinstance(error, urllib.error.HTTPError):
        return error.code in TEMPORARY
    if isinstance(error, urllib.error.URLError):
        return not isinstance(error.reason, ssl.SSLCertVerificationError)
    return True


def retry(url, attempt, sleep):
    """What attempt returns, called again after each temporary failure until WAITS runs out."""
    for wait in WAITS:
        try:
            return attempt()
        except (urllib.error.URLError, http.client.HTTPException, ConnectionError, TimeoutError) as error:
            if not is_temporary(error):
                raise
            print(f"::warning::Downloading {url} failed ({error}); retrying in {wait}s", flush=True)
        sleep(wait)
    return attempt()


def pieces(url, headers, timeout):
    """The body at url a piece at a time; IncompleteRead when the connection closes early."""
    request = urllib.request.Request(url, headers=headers or {})
    with urllib.request.urlopen(request, timeout=timeout) as response:
        while piece := response.read(PIECE):
            yield piece
        # A sized read ends quietly when the connection does, leaving the length still owed
        if response.length:
            raise http.client.IncompleteRead(b"", response.length)


def fetch(url, headers=None, timeout=300, sleep=time.sleep):
    """The body at url, waiting up to timeout seconds for each read."""
    return retry(url, lambda: b"".join(pieces(url, headers, timeout)), sleep)


def save(url, path, headers=None, timeout=300, sleep=time.sleep):
    """Write the body at url to path a piece at a time, for one too big to hold; its sha256."""
    def attempt():
        digest = hashlib.sha256()
        with open(path, "wb") as out:
            for piece in pieces(url, headers, timeout):
                digest.update(piece)
                out.write(piece)
        return digest.hexdigest()
    return retry(url, attempt, sleep)
