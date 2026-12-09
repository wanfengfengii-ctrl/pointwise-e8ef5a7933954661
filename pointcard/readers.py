"""``read(offset, k)`` callables for byte containers and OS files.

Contract (matching the task statement):

* returns up to ``k`` bytes starting at absolute ``offset``;
* a shorter result means the underlying stream ended inside the request;
* an empty ``bytes`` result marks end of stream;
* never raises past the end — callers interpret short/empty reads.
"""

from __future__ import annotations

import os
from collections.abc import Callable

ReadFn = Callable[[int, int], bytes]


def bytes_reader(data: bytes) -> ReadFn:
    """Reader over an in-memory buffer (supports deliberate short reads)."""

    if not isinstance(data, bytes):
        raise TypeError("bytes_reader needs bytes")

    def read(offset: int, k: int) -> bytes:
        if offset < 0 or k < 0:
            raise ValueError("offset and k must be non-negative")
        return data[offset : offset + k]

    return read


def file_reader(path: str | os.PathLike[str], chunk_cap: int = 4096) -> ReadFn:
    """Reader over a file that never returns more than ``chunk_cap`` bytes.

    The cap keeps every individual ``read`` call small and exercises the
    short-read retry paths in the parsers.
    """

    path = os.fspath(path)

    def read(offset: int, k: int) -> bytes:
        if offset < 0 or k < 0:
            raise ValueError("offset and k must be non-negative")
        if k == 0:
            return b""
        want = min(k, chunk_cap)
        fd = os.open(path, os.O_RDONLY)
        try:
            os.lseek(fd, offset, os.SEEK_SET)
            return os.read(fd, want)
        finally:
            os.close(fd)

    return read
