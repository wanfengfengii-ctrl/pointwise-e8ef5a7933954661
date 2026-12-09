#!/usr/bin/env python3
"""Mint a point card from a BC01 volume path.

Exit status 0 with the output path printed on success; exit status 3
when the volume is rejected (``make_card`` returned ``None``).
"""

from __future__ import annotations

import os
import sys
import time
import tracemalloc

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from pointcard import make_card  # noqa: E402
from pointcard.readers import file_reader  # noqa: E402


def main(argv: list[str]) -> int:
    if len(argv) != 3:
        print(f"usage: {argv[0]} INPUT.bc01 OUTPUT.bcac", file=sys.stderr)
        return 2
    src, dst = argv[1], argv[2]

    tracemalloc.start()
    t0 = time.perf_counter()
    card = make_card(file_reader(src))
    elapsed = time.perf_counter() - t0
    _, peak_delta = tracemalloc.get_traced_memory()
    tracemalloc.stop()

    if card is None:
        print(f"REJECTED: {src}", file=sys.stderr)
        return 3
    with open(dst, "wb") as fh:
        fh.write(card)
    print(
        f"OK {src} -> {dst} ({len(card)} bytes, "
        f"{elapsed:.3f}s, peak +{peak_delta / 1048576:.2f} MiB)"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
