"""Vendored ``bandcopy`` helper library.

The task requires a ``bandcopy.pack(chunks)`` helper that consumes an
iterable of ``bytes`` pieces in a *single pass* and re-emits pieces whose
length never exceeds 4 KiB.  No such package is published on the package
index and the runtime environment has no installer, so the small
contract described in the task is implemented locally.

The implementation never materialises the whole stream: it walks the
input iterator once and only retains at most one outstanding piece
(<= 4 KiB) as buffer.
"""

from __future__ import annotations

from collections.abc import Iterator
from typing import Iterable

__all__ = ["pack", "MAX_PIECE"]

MAX_PIECE = 4 * 1024


def pack(chunks: Iterable[bytes]) -> Iterator[bytes]:
    """Yield ``bytes`` pieces of at most :data:`MAX_PIECE` bytes.

    ``chunks`` is consumed lazily in one pass.  Small input pieces are
    packed together up to the 4 KiB limit; an input piece larger than
    the limit is split.  Every emitted piece is plain ``bytes`` and is
    non-empty; empty input yields no output.
    """
    if isinstance(chunks, (bytes, bytearray, memoryview)):
        raise TypeError("pack expects an iterable of bytes, not a single buffer")

    buf = b""
    for piece in chunks:
        if not isinstance(piece, bytes):
            raise TypeError("pack only accepts bytes pieces")
        if not piece:
            continue
        buf += piece
        while len(buf) >= MAX_PIECE:
            yield buf[:MAX_PIECE]
            buf = buf[MAX_PIECE:]
    if buf:
        yield buf
