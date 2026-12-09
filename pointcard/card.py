"""Point-card construction and windowed, budget-checked card reading.

Card layout (little-endian, full specification in ``CARD_FORMAT.md``)::

    header  = b"BCAC" + u8 version(=1) + u64 total_points + u32 segments
    entry   = u64 start + u64 count + u8 period + 32 pattern bytes  (49 B)
    crc     = u32 CRC32 over every preceding byte

Cards are built through :func:`bandcopy.pack`, so every emitted chunk
is a single-pass ``bytes`` piece no larger than 4 KiB.  Reads performed
by :func:`at` never exceed 8 KiB in total per call thanks to binary
search over the directory plus at most 64 sequential entry fetches.
"""

from __future__ import annotations

import struct
import zlib
from collections.abc import Callable, Iterator

from bandcopy import pack

from .canonical import canonicalize
from .format import (
    AT_MAX_N,
    CARD_CRC_SIZE,
    CARD_ENTRY_FMT,
    CARD_ENTRY_SIZE,
    CARD_HEADER_FMT,
    CARD_HEADER_SIZE,
    CARD_MAGIC,
    CARD_MAX_BYTES,
    CARD_VERSION,
    CRC_FMT,
    MAX_PERIOD,
    MAX_TOTAL_POINTS,
    WINDOW_MAX_READ_BYTES,
)
from .volume import VolumeError, parse_volume

ReadFn = Callable[[int, int], bytes]


class CardError(ValueError):
    """Raised when a card is structurally invalid."""


# --- construction ----------------------------------------------------------


def card_chunks(segments: list[tuple[int, bytes]]) -> Iterator[bytes]:
    """Yield the card as single-pass pieces of at most 4 KiB.

    The segment list itself is O(number of records); the card body is
    streamed through :func:`bandcopy.pack` and its running CRC is folded
    in without retaining the emitted bytes.
    """
    total_points = sum(count for count, _ in segments)
    if total_points > MAX_TOTAL_POINTS:
        raise CardError("total point count exceeds 2^40")

    def body_pieces() -> Iterator[bytes]:
        yield struct.pack(
            CARD_HEADER_FMT,
            CARD_MAGIC,
            CARD_VERSION,
            total_points,
            len(segments),
        )
        start = 0
        for count, pattern in segments:
            if count <= 0 or not 1 <= len(pattern) <= MAX_PERIOD:
                raise CardError("illegal canonical segment")
            yield struct.pack(
                CARD_ENTRY_FMT,
                start,
                count,
                len(pattern),
                pattern.ljust(32, b"\x00"),
            )
            start += count
        if start != total_points:
            raise CardError("segment counts do not cover the card")

    crc = 0
    for piece in pack(body_pieces()):
        crc = zlib.crc32(piece, crc)
        yield piece
    yield from pack([struct.pack(CRC_FMT, crc)])


def make_card(read: ReadFn) -> bytes | None:
    """Validate a BC01 volume through ``read`` and return card bytes.

    Returns ``None`` for any malformed volume.  The call holds no global
    state, so a later good volume in the same process is accepted.
    """
    try:
        raw = parse_volume(read)
        segments = canonicalize(raw)
        card = b"".join(card_chunks(segments))
    except (VolumeError, CardError, struct.error, OverflowError, EOFError):
        return None
    if len(card) > CARD_MAX_BYTES:
        return None
    return card


# --- reading ---------------------------------------------------------------


class _BudgetReader:
    def __init__(self, read: ReadFn, budget: int = WINDOW_MAX_READ_BYTES):
        self._read = read
        self._budget = budget
        self.used = 0

    def take(self, offset: int, k: int) -> bytes:
        if self.used + k > self._budget:
            raise CardError("window read budget exceeded")
        chunks: list[bytes] = []
        remaining = k
        while remaining:
            chunk = self._read(offset, remaining)
            if not isinstance(chunk, bytes):
                raise CardError("read() must return bytes")
            if not chunk:
                raise CardError("truncated card")
            if len(chunk) > remaining:
                raise CardError("read() returned more bytes than requested")
            chunks.append(chunk)
            offset += len(chunk)
            remaining -= len(chunk)
        self.used += k
        return b"".join(chunks)


def _is_plain_int(value: object) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


def at(read: ReadFn, i: int, n: int) -> tuple[bytes, int]:
    """Return ``(n A-bytes from zero-based index i, peak-to-peak)``.

    Only the previously issued card is accessed through ``read``.
    Raises :class:`ValueError` for illegal arguments, an out-of-window
    request or an unreadable card.  Total bytes requested from ``read``
    are guaranteed at most 8 KiB (and usually well below 1 KiB).
    """
    if not _is_plain_int(i) or not _is_plain_int(n):
        raise ValueError("i and n must be integers")
    if i < 0 or not 1 <= n <= AT_MAX_N:
        raise ValueError("require i >= 0 and 1 <= n <= 64")

    br = _BudgetReader(read)
    header = br.take(0, CARD_HEADER_SIZE)
    magic, version, total_points, seg_count = struct.unpack(
        CARD_HEADER_FMT, header
    )
    if magic != CARD_MAGIC or version != CARD_VERSION:
        raise ValueError("not a point card")
    if seg_count == 0 or total_points > MAX_TOTAL_POINTS:
        raise ValueError("invalid card header")
    if i + n > total_points:
        raise ValueError("window extends past end of card")

    def load_entry(index: int) -> tuple[int, int, bytes]:
        raw = br.take(
            CARD_HEADER_SIZE + index * CARD_ENTRY_SIZE, CARD_ENTRY_SIZE
        )
        start, count, period, pattern = struct.unpack(CARD_ENTRY_FMT, raw)
        if not 1 <= period <= MAX_PERIOD or count == 0:
            raise ValueError("invalid card directory entry")
        return start, count, pattern[:period]

    # Binary search for the entry containing index i.
    lo, hi = 0, seg_count - 1
    while lo < hi:
        mid = (lo + hi + 1) // 2
        start, _count, _pattern = load_entry(mid)
        if start <= i:
            lo = mid
        else:
            hi = mid - 1
    entry_index = lo

    start, count, pattern = load_entry(entry_index)
    if not start <= i < start + count:
        raise ValueError("card directory does not cover requested index")

    values = bytearray()
    pos = i
    idx = entry_index
    while len(values) < n:
        offset_in_entry = pos - start
        take = min(n - len(values), count - offset_in_entry)
        p = len(pattern)
        for j in range(take):
            values.append(pattern[(offset_in_entry + j) % p])
        pos += take
        if len(values) < n:
            idx += 1
            if idx >= seg_count:
                raise ValueError("card directory ended before window filled")
            start, count, pattern = load_entry(idx)
            if start != pos:
                raise ValueError("non-contiguous card directory")

    out = bytes(values)
    return out, max(out) - min(out)


def verify_card(read: ReadFn) -> int:
    """Fully validate a card (structure, contiguity, CRC). Return point count."""
    header = read(0, CARD_HEADER_SIZE)
    if len(header) < CARD_HEADER_SIZE:
        raise CardError("truncated card header")
    magic, version, total_points, seg_count = struct.unpack(
        CARD_HEADER_FMT, header
    )
    if magic != CARD_MAGIC or version != CARD_VERSION:
        raise CardError("bad card magic/version")
    if seg_count == 0 or total_points > MAX_TOTAL_POINTS:
        raise CardError("invalid card header")

    crc = zlib.crc32(header)
    expected_start = 0
    for index in range(seg_count):
        raw = read(
            CARD_HEADER_SIZE + index * CARD_ENTRY_SIZE, CARD_ENTRY_SIZE
        )
        if len(raw) != CARD_ENTRY_SIZE:
            raise CardError("truncated card directory")
        crc = zlib.crc32(raw, crc)
        start, count, period, pattern = struct.unpack(CARD_ENTRY_FMT, raw)
        if start != expected_start or count == 0:
            raise CardError("non-contiguous card directory")
        if not 1 <= period <= MAX_PERIOD:
            raise CardError("invalid card period")
        if pattern[period:] != b"\x00" * (32 - period):
            raise CardError("non-zero card pattern padding")
        expected_start = start + count
    if expected_start != total_points:
        raise CardError("card directory does not cover declared points")

    crc_raw = read(
        CARD_HEADER_SIZE + seg_count * CARD_ENTRY_SIZE, CARD_CRC_SIZE
    )
    if len(crc_raw) != CARD_CRC_SIZE:
        raise CardError("truncated card CRC")
    (expected_crc,) = struct.unpack(CRC_FMT, crc_raw)
    if crc != expected_crc:
        raise CardError("card CRC mismatch")
    if read(
        CARD_HEADER_SIZE + seg_count * CARD_ENTRY_SIZE + CARD_CRC_SIZE, 1
    ):
        raise CardError("trailing bytes after card CRC")
    return total_points
