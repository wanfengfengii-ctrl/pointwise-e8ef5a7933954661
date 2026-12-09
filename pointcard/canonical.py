"""Canonical normalization of the channel-A point sequence.

A channel-A stream is described by records of ``(count, p, pattern)``.
The same infinite-by-infinite sequence may be written with different
record cuts, periods (e.g. period 3 vs. the equivalent period 6) or B
channel content.  To guarantee byte-identical cards for identical A
sequences we:

1. reduce every pattern to its *minimal* period, then
2. greedily merge adjacent segments whose periodic byte sequences agree
   across the boundary for at least one whole common period.

Both operations depend only on the resulting byte sequence, so any two
legal encodings of one sequence canonicalize to the same segment list.
Point counts are kept as integers; no per-point array is ever built.
"""

from __future__ import annotations

from math import gcd

from .volume import RawSegment


def minimal_period(pattern: bytes) -> bytes:
    """Return the shortest prefix whose repetition reproduces ``pattern``."""
    n = len(pattern)
    for d in range(1, n):
        if n % d == 0 and pattern[:d] * (n // d) == pattern:
            return pattern[:d]
    return pattern


def _lcm(a: int, b: int) -> int:
    return a // gcd(a, b) * b


def _segments_join(
    left_count: int,
    left: bytes,
    right: bytes,
    right_count: int,
) -> bool:
    """Whether ``right`` continues ``left``'s periodic sequence seamlessly."""
    p1, p2 = len(left), len(right)
    span = min(_lcm(p1, p2), right_count)
    for j in range(span):
        if right[j % p2] != left[(left_count + j) % p1]:
            return False
    return True


def canonicalize(raw: list[RawSegment]) -> list[tuple[int, bytes]]:
    """Return deterministic ``(count, minimal_pattern)`` segments."""
    out: list[list] = []  # mutable [count, pattern]
    for seg in raw:
        pattern = minimal_period(seg.pattern)
        count = seg.count
        if out and _segments_join(out[-1][0], out[-1][1], pattern, count):
            out[-1][0] += count
            # The joined sequence keeps the left period, but the merged
            # segment may admit a shorter one (e.g. p=6 folded into p=3).
            out[-1][1] = minimal_period(out[-1][1])
        else:
            out.append([count, pattern])
    return [(c, p) for c, p in out]
