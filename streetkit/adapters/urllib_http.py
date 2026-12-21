"""HTTP over the standard library, with the User-Agent the public services ask for."""

from __future__ import annotations

import shutil
import time
import urllib.error
import urllib.request
from pathlib import Path

USER_AGENT = "streetkit/0.1 (open data 3D map)"
DOWNLOAD_ATTEMPTS = 6


class UrllibHttp:
    """An HttpClient over urllib."""

    def get(self, url: str, *, timeout: float = 240, data: bytes | None = None) -> bytes:
        req = urllib.request.Request(url, data=data, headers={"User-Agent": USER_AGENT})
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return r.read()

    def download(self, url: str, path: Path) -> None:
        """To a file, in pieces, and only under its name once it is whole."""
        part = path.with_suffix(path.suffix + ".part")
        req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
        for attempt in range(DOWNLOAD_ATTEMPTS):
            try:
                with urllib.request.urlopen(req, timeout=240) as r, open(part, "wb") as f:
                    shutil.copyfileobj(r, f, 1 << 20)
                part.replace(path)
                return
            except (urllib.error.URLError, TimeoutError):
                if attempt == DOWNLOAD_ATTEMPTS - 1:
                    raise
                time.sleep(2 ** attempt * 5)   # public services fail for a while under load
