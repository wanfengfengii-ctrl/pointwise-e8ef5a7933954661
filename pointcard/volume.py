"""Streaming parser / validator for BC01 source volumes.

A volume is::

    magic  = b"BC01"
    nrec   = u16 LE, 1..512
    record = u64 point_count (>=1), u8 period p (1..32), p A-bytes, p B-bytes
    crc    = u32 LE CRC32 over every preceding byte

The parser reads through the supplied ``read(offset, k)`` callable once,
verifies CRC incrementally, rejects truncation / trailing bytes / illegal
counts, and emits the channel-A description as compact
``(count, pattern_bytes)`` segments (B bytes are validated then dropped).
Memory stays O(number of records); point data is never expanded.
"""

from __future__ import annotations

import struct
import zlib
from collections.abc import Callable
from dataclasses import dataclass

from .format import (
    COUNT_FMT,
    COUNT_SIZE,
    CRC_FMT,
    CRC_SIZE,
    MAX_PERIOD,
    MAX_RECORDS,
    MAX_TOTAL_POINTS,
    PERIOD_FMT,
    PERIOD_SIZE,
    POINT_COUNT_FMT,
    POINT_COUNT_SIZE,
    VOLUME_MAGIC,
    VOLUME_MAGIC_LEN,
)

ReadFn = Callable[[int, int], bytes]


class VolumeError(ValueError):
    """Raised for every malformed-volume condition."""


@dataclass(frozen=True)
class RawSegment:
    count: int
    pattern: bytes  # A bytes for one record (length p, 1..32)


class _Cursor:
    """Offset-tracked reader over a short-read-capable ``read`` callable."""

    def __init__(self, read: ReadFn):
        self._read = read
        self.offset = 0

    def take(self, k: int) -> bytes:
        chunks: list[bytes] = []
        remaining = k
        while remaining:
            chunk = self._read(self.offset, remaining)
            if not isinstance(chunk, bytes):
                raise VolumeError("read() must return bytes")
            if not chunk:
                raise VolumeError("truncated volume")
            if len(chunk) > remaining:
                raise VolumeError("read() returned more bytes than requested")
            chunks.append(chunk)
            self.offset += len(chunk)
            remaining -= len(chunk)
        return b"".join(chunks)


def parse_volume(read: ReadFn) -> list[RawSegment]:
    """Validate one volume and return its A-channel raw segments.

    Raises :class:`VolumeError` on any structural or CRC violation,
    including trailing bytes after the CRC word.  The function is
    stateless: a rejection leaves no process-wide residue, so the next
    good volume is accepted normally.
    """
    cur = _Cursor(read)
    crc = 0

    def feed(data: bytes) -> None:
        nonlocal crc
        crc = zlib.crc32(data, crc)

    magic = cur.take(VOLUME_MAGIC_LEN)
    feed(magic)
    if magic != VOLUME_MAGIC:
        raise VolumeError("bad magic")

    count_raw = cur.take(COUNT_SIZE)
    feed(count_raw)
    (nrec,) = struct.unpack(COUNT_FMT, count_raw)
    if not 1 <= nrec <= MAX_RECORDS:
        raise VolumeError("illegal record count")

    segments: list[RawSegment] = []
    total = 0
    for _ in range(nrec):
        pc_raw = cur.take(POINT_COUNT_SIZE)
        feed(pc_raw)
        (count,) = struct.unpack(POINT_COUNT_FMT, pc_raw)
        if count == 0:
            raise VolumeError("zero point count")
        total += count
        if total > MAX_TOTAL_POINTS:
            raise VolumeError("total point count exceeds 2^40")

        p_raw = cur.take(PERIOD_SIZE)
        feed(p_raw)
        (period,) = struct.unpack(PERIOD_FMT, p_raw)
        if not 1 <= period <= MAX_PERIOD:
            raise VolumeError("illegal period")

        pattern = cur.take(period)
        feed(pattern)
        b_bytes = cur.take(period)  # validated and CRC-covered, then dropped
        feed(b_bytes)
        segments.append(RawSegment(count=count, pattern=pattern))

    crc_raw = cur.take(CRC_SIZE)
    (expected,) = struct.unpack(CRC_FMT, crc_raw)
    if crc != expected:
        raise VolumeError("CRC mismatch")

    trailing = read(cur.offset, 1)
    if trailing:
        raise VolumeError("trailing bytes after CRC")

    return segments
