#!/usr/bin/env python3
"""Prepare the two rated BC01 source volumes under ``materials/``.

The volumes describe 2^38 points each but occupy only a few dozen bytes
because periodic records are stored as patterns, never expanded.
"""

from __future__ import annotations

import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from pointcard.synth import build_volume, rated_volume_a, rated_volume_b  # noqa: E402


def main() -> int:
    out_dir = os.path.join(
        os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
        "materials",
    )
    os.makedirs(out_dir, exist_ok=True)

    targets = [
        ("volume_a.bc01", build_volume(rated_volume_a())),
        ("volume_b.bc01", build_volume(rated_volume_b())),
    ]
    for name, blob in targets:
        path = os.path.join(out_dir, name)
        with open(path, "wb") as fh:
            fh.write(blob)
        print(f"wrote {path} ({len(blob)} bytes)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
