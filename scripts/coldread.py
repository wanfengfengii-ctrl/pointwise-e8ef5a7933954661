#!/usr/bin/env python3
"""Standalone, stdlib-only reader for published BCAC point cards.

This script deliberately imports nothing from the ``pointcard`` package:
it is the independent reference implementation of the format documented
in ``CARD_FORMAT.md`` and proves the card is usable without the minting
library.  All reads go through an ``read(offset, k)``-style callable and
the ``at`` subcommand enforces the <=8 KiB per-window read budget.

Subcommands
-----------
verify CARD                 full structural + CRC validation
at CARD I N                 windowed decode of N A-bytes from index I
info CARD                   dump header and directory summary
"""

from __future__ import annotations

import os
import struct
import sys
import zlib

CARD_MAGIC = b"BCAC"
CARD_VERSION = 1
HEADER_FMT = "<4sBQI"
HEADER_SIZE = struct.calcsize(HEADER_FMT)  # 17
ENTRY_FMT = "<QQB32s"
ENTRY_SIZE = struct.calcsize(ENTRY_FMT)    # 49
CRC_FMT = "<I"
CRC_SIZE = 4
WINDOW_BUDGET = 8 * 1024


class ColdError(Exception):
    pass


def make_file_read(path: str, cap: int = 4096):
    def read(offset: int, k: int) -> bytes:
        if k <= 0:
            return b""
        fd = os.open(path, os.O_RDONLY)
        try:
            os.lseek(fd, offset, os.SEEK_SET)
            return os.read(fd, min(k, cap))
        finally:
            os.close(fd)

    return read


def _exact(read, offset: int, size: int, budget: list[int] | None = None) -> bytes:
    chunks = []
    remaining = size
    while remaining:
        if budget is not None and budget[0] + size > WINDOW_BUDGET:
            raise ColdError("8 KiB window read budget exceeded")
        chunk = read(offset, remaining)
        if not chunk:
            raise ColdError("unexpected end of card")
        chunks.append(chunk)
        offset += len(chunk)
        remaining -= len(chunk)
    if budget is not None:
        budget[0] += size
    return b"".join(chunks)


def cmd_verify(path: str) -> int:
    read = make_file_read(path)
    header = _exact(read, 0, HEADER_SIZE)
    magic, version, total_points, seg_count = struct.unpack(HEADER_FMT, header)
    if magic != CARD_MAGIC or version != CARD_VERSION:
        raise ColdError("bad magic/version")
    if seg_count == 0:
        raise ColdError("zero segments")
    crc = zlib.crc32(header)
    expected_start = 0
    for idx in range(seg_count):
        raw = _exact(read, HEADER_SIZE + idx * ENTRY_SIZE, ENTRY_SIZE)
        crc = zlib.crc32(raw, crc)
        start, count, period, pattern = struct.unpack(ENTRY_FMT, raw)
        if start != expected_start or count == 0:
            raise ColdError("directory not contiguous")
        if not 1 <= period <= 32:
            raise ColdError("bad period")
        if pattern[period:] != b"\x00" * (32 - period):
            raise ColdError("non-zero pattern padding")
        expected_start = start + count
    if expected_start != total_points:
        raise ColdError("directory coverage mismatch")
    crc_raw = _exact(read, HEADER_SIZE + seg_count * ENTRY_SIZE, CRC_SIZE)
    (expected_crc,) = struct.unpack(CRC_FMT, crc_raw)
    if crc != expected_crc:
        raise ColdError("CRC mismatch")
    if read(HEADER_SIZE + seg_count * ENTRY_SIZE + CRC_SIZE, 1):
        raise ColdError("trailing bytes")
    print(
        f"OK {path}: {seg_count} segment(s), {total_points} points "
        f"({total_points / (1 << 38):.3f} x 2^38)"
    )
    return 0


def cmd_info(path: str) -> int:
    read = make_file_read(path)
    header = _exact(read, 0, HEADER_SIZE)
    magic, version, total_points, seg_count = struct.unpack(HEADER_FMT, header)
    print(f"magic={magic!r} version={version} points={total_points} segments={seg_count}")
    for idx in range(seg_count):
        raw = _exact(read, HEADER_SIZE + idx * ENTRY_SIZE, ENTRY_SIZE)
        start, count, period, pattern = struct.unpack(ENTRY_FMT, raw)
        print(
            f"  [{idx}] start={start} count={count} period={period} "
            f"pattern={pattern[:period].hex()}"
        )
    return 0


def cmd_at(path: str, i: int, n: int) -> int:
    if not (isinstance(i, int) and isinstance(n, int)) or isinstance(i, bool) or isinstance(n, bool):
        raise ColdError("i and n must be integers")
    if i < 0 or not 1 <= n <= 64:
        raise ColdError("require i >= 0 and 1 <= n <= 64")
    read = make_file_read(path)
    budget = [0]
    header = _exact(read, 0, HEADER_SIZE, budget)
    magic, version, total_points, seg_count = struct.unpack(HEADER_FMT, header)
    if magic != CARD_MAGIC or version != CARD_VERSION:
        raise ColdError("bad magic/version")
    if i + n > total_points:
        raise ColdError("window out of bounds")

    def entry(idx: int):
        raw = _exact(read, HEADER_SIZE + idx * ENTRY_SIZE, ENTRY_SIZE, budget)
        start, count, period, pattern = struct.unpack(ENTRY_FMT, raw)
        return start, count, pattern[:period]

    lo, hi = 0, seg_count - 1
    while lo < hi:
        mid = (lo + hi + 1) // 2
        start, _, _ = entry(mid)
        if start <= i:
            lo = mid
        else:
            hi = mid - 1
    start, count, pattern = entry(lo)
    if not start <= i < start + count:
        raise ColdError("directory does not cover index")

    out = bytearray()
    pos, idx = i, lo
    while len(out) < n:
        off = pos - start
        take = min(n - len(out), count - off)
        p = len(pattern)
        for j in range(take):
            out.append(pattern[(off + j) % p])
        pos += take
        if len(out) < n:
            idx += 1
            start, count, pattern = entry(idx)
            if start != pos:
                raise ColdError("directory gap")
    p2p = max(out) - min(out)
    print(f"bytes={out.hex()} peak_to_peak={p2p} read_bytes={budget[0]}")
    return 0


def main(argv: list[str]) -> int:
    if len(argv) < 2:
        print(__doc__, file=sys.stderr)
        return 2
    cmd, rest = argv[1], argv[2:]
    try:
        if cmd == "verify" and len(rest) == 1:
            return cmd_verify(rest[0])
        if cmd == "info" and len(rest) == 1:
            return cmd_info(rest[0])
        if cmd == "at" and len(rest) == 3:
            return cmd_at(rest[0], int(rest[1]), int(rest[2]))
    except ColdError as exc:
        print(f"REJECTED: {exc}", file=sys.stderr)
        return 1
    print(__doc__, file=sys.stderr)
    return 2


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
