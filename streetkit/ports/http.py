"""The network, as far as the adapters need it: a GET and a download that survives a flaky public service."""

from __future__ import annotations

from pathlib import Path
from typing import Protocol


class HttpClient(Protocol):
    def get(self, url: str, *, timeout: float = 240, data: bytes | None = None) -> bytes:
        """The body of a response. `data` makes it a POST."""

    def download(self, url: str, path: Path) -> None:
        """To a file, in pieces, and only under its name once it is whole. Retries for as long as the service is down."""
