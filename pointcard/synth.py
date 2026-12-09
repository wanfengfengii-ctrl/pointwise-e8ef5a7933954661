"""Generation of BC01 volumes for material preparation and demos.

This is test/demo scaffolding, not part of the parsing contract: volumes
are emitted already fully sealed with the CRC32 trailer.
"""

from __future__ import annotations

import struct
import zlib

from .format import (
    COUNT_FMT,
    CRC_FMT,
    PERIOD_FMT,
    POINT_COUNT_FMT,
    VOLUME_MAGIC,
)


def build_volume(records: list[tuple[int, int, bytes, bytes]]) -> bytes:
    """Build a sealed BC01 volume from ``(count, period, a_pat, b_pat)``."""
    if not 1 <= len(records) <= 512:
        raise ValueError("record count must be 1..512")
    out = bytearray(VOLUME_MAGIC)
    out += struct.pack(COUNT_FMT, len(records))
    for count, period, a_pat, b_pat in records:
        if count <= 0 or not 1 <= period <= 32:
            raise ValueError("illegal record")
        if len(a_pat) != period or len(b_pat) != period:
            raise ValueError("pattern length must equal period")
        out += struct.pack(POINT_COUNT_FMT, count)
        out += struct.pack(PERIOD_FMT, period)
        out += a_pat
        out += b_pat
    out += struct.pack(CRC_FMT, zlib.crc32(out))
    return bytes(out)


# Rated volume: 2^38 points, base cycle 00/ff/11, one 42 spike at 2^37 + 1.
RATED_TOTAL = 1 << 38
SPIKE_INDEX = (1 << 37) + 1
BASE_A = b"\x00\xff\x11"


def _a_pattern(start: int, period: int) -> bytes:
    return bytes(BASE_A[(start + j) % 3] for j in range(period))


def rated_volume_a() -> list[tuple[int, int, bytes, bytes]]:
    """Single-period (p=3) encoding of the rated A sequence."""
    before = SPIKE_INDEX  # points [0 .. SPIKE_INDEX-1]
    after = RATED_TOTAL - SPIKE_INDEX - 1
    return [
        (before, 3, _a_pattern(0, 3), b"\xaa\xbb\xcc"),
        (1, 1, b"\x2a", b"\x7f"),
        # After the single 42 spike the global index-mod-3 phase resumes.
        (after, 3, _a_pattern(SPIKE_INDEX + 1, 3), b"\x01\x02\x03"),
    ]


def rated_volume_b() -> list[tuple[int, int, bytes, bytes]]:
    """Re-cut, mixed p=3/p=6 encoding with an unrelated B channel."""
    cut1 = 1 << 36
    cut2 = 1 << 37
    spike = SPIKE_INDEX
    after = RATED_TOTAL - spike - 1
    return [
        # [0, cut1): plain period-3 spelling.
        (cut1, 3, _a_pattern(0, 3), b"\x10\x20\x30"),
        # [cut1, cut2): same phase, written as a doubled period-6 pattern.
        (cut2 - cut1, 6, _a_pattern(cut1, 6), b"\xde\xad\xbe\xef\x00\x11"),
        # [cut2, spike): back to period 3 ending right before the 42.
        (spike - cut2, 3, _a_pattern(cut2, 3), b"\x99\x88\x77"),
        (1, 1, b"\x2a", b"\x00"),
        # (spike, end): period-6 spelling, phase resumed after 42.
        (after, 6, _a_pattern(spike + 1, 6), b"\x65\x43\x21\x65\x43\x21"),
    ]


def simple_volume(records: list[tuple[int, bytes, bytes]]) -> bytes:
    """Convenience: ``(count, a_pattern, b_pattern)`` sealed volume."""
    return build_volume([(c, len(a), a, b) for c, a, b in records])


def tamper(volume: bytes, kind: str) -> bytes:
    """Produce a deliberately invalid volume for rejection demos."""
    data = bytearray(volume)
    if kind == "magic":
        data[0:4] = b"XXXX"
    elif kind == "count":
        data[4:6] = b"\x00\x00"  # zero records is illegal
    elif kind == "period":
        # first record's period byte sits right after its u64 count
        data[4 + 2 + 8] = 0
    elif kind == "truncate":
        return bytes(data[:-7])
    elif kind == "trailing":
        return bytes(data) + b"\x00"
    elif kind == "crc":
        data[-1] ^= 0xFF
    else:
        raise ValueError(f"unknown tamper kind: {kind}")
    return bytes(data)
