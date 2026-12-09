#!/usr/bin/env python3
"""End-to-end demonstration required by the task.

Scenarios, all driven through the real ``read(offset, k)`` interface:

1. controlled rejection of every malformed-volume class;
2. a good volume accepted in the same process right after rejection;
3. the two 2^38-point rated volumes (different B channel, re-cut, mixed
   p=3/p=6 period spelling) producing byte-identical cards;
4. windowed cold reads including the stated 00ff00ff example and the
   isolated 42 spike, with per-window read totals reported.
"""

from __future__ import annotations

import os
import subprocess
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from pointcard import at, make_card  # noqa: E402
from pointcard.format import WINDOW_MAX_READ_BYTES  # noqa: E402
from pointcard.readers import bytes_reader  # noqa: E402
from pointcard.synth import (  # noqa: E402
    RATED_TOTAL,
    SPIKE_INDEX,
    build_volume,
    rated_volume_a,
    rated_volume_b,
    simple_volume,
    tamper,
)

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def section(title: str) -> None:
    print(f"\n=== {title} ===")


def main() -> int:
    section("1. rejection of malformed volumes, then continued acceptance")
    good = simple_volume([(4, b"\x00\xff", b"\x30\x40")])
    cases = {
        "bad magic": tamper(good, "magic"),
        "illegal record count": tamper(good, "count"),
        "illegal period": tamper(good, "period"),
        "truncation": tamper(good, "truncate"),
        "trailing bytes": tamper(good, "trailing"),
        "CRC error": tamper(good, "crc"),
    }
    rejected = 0
    for label, blob in cases.items():
        result = make_card(bytes_reader(blob))
        status = "None" if result is None else "CARD?! "
        print(f"  {label:22s} -> {status}")
        if result is None:
            rejected += 1
    assert rejected == len(cases), "not all malformed volumes were rejected"

    recovery = make_card(bytes_reader(good))
    assert recovery is not None, "good volume not accepted after bad ones"
    print(f"  good volume after the rejects -> card {len(recovery)} bytes "
          f"(process keeps accepting)")

    section("2. rated 2^38 volumes: identical A, different spelling")
    vol_a = build_volume(rated_volume_a())
    vol_b = build_volume(rated_volume_b())
    print(f"  source volume A: {len(vol_a)} bytes, "
          f"{len(rated_volume_a())} record(s), period spelling p=3 only")
    print(f"  source volume B: {len(vol_b)} bytes, "
          f"{len(rated_volume_b())} record(s), re-cut, mixed p=3/p=6, "
          f"different B channel")
    card_a = make_card(bytes_reader(vol_a))
    card_b = make_card(bytes_reader(vol_b))
    assert card_a is not None and card_b is not None
    print(f"  card sizes: {len(card_a)} / {len(card_b)} bytes "
          f"(limit 65536)")
    assert card_a == card_b, "cards differ despite identical A sequence"
    print(f"  cards byte-identical: True ({len(card_a)} bytes)")

    section("3. windowed reads through at(read, i, n)")
    probe = simple_volume([(4, b"\x00\xff", b"\x30\x40")])  # A = 00 ff 00 ff
    probe_card = make_card(bytes_reader(probe))
    assert probe_card is not None
    window, p2p = at(bytes_reader(probe_card), 1, 2)
    print(f"  00ff00ff at(1, 2) -> ({window.hex()}, {p2p}) "
          f"(expected ff00, 255)")
    assert (window, p2p) == (b"\xff\x00", 255)

    # Budget accounting wrapper around the rated card.
    totals: list[int] = []

    def budgeted_read(offset: int, k: int):
        totals.append(k)
        return bytes_reader(card_a)(offset, k)

    checks = [
        (0, 64),
        (SPIKE_INDEX - 2, 5),       # straddles the 42 spike
        (RATED_TOTAL - 64, 64),     # tail window
    ]
    for i, n in checks:
        totals.clear()
        window, p2p = at(budgeted_read, i, n)
        requested = sum(totals)
        print(f"  at({i}, {n}): {window.hex()[:32]}"
              f"{'...' if n > 16 else ''} p2p={p2p} "
              f"read_total={requested}B (<= {WINDOW_MAX_READ_BYTES}B)")
        assert requested <= WINDOW_MAX_READ_BYTES
    spike_window, _ = at(bytes_reader(card_a), SPIKE_INDEX, 1)
    assert spike_window == b"\x2a", spike_window
    print(f"  isolated spike at index {SPIKE_INDEX} -> {spike_window.hex()} (42)")

    section("4. illegal at() arguments raise ValueError")
    for bad_i, bad_n in [(-1, 4), (0, 0), (0, 65), (RATED_TOTAL, 1), (1.0, 2)]:
        try:
            at(bytes_reader(card_a), bad_i, bad_n)
        except ValueError as exc:
            print(f"  at({bad_i!r}, {bad_n!r}) -> ValueError: {exc}")
        else:
            raise AssertionError(f"expected ValueError for ({bad_i}, {bad_n})")
    try:
        at(bytes_reader(card_a), True, 2)
    except ValueError:
        print("  at(True, 2) -> ValueError (bool rejected)")
    else:
        raise AssertionError("bool must be rejected")

    section("5. independent cold reader (stdlib-only, no pointcard import)")
    with tempfile.TemporaryDirectory() as tmp:
        card_path = os.path.join(tmp, "rated.bcac")
        with open(card_path, "wb") as fh:
            fh.write(card_a)
        cold = os.path.join(ROOT, "scripts", "coldread.py")
        for argv in [
            ["verify", card_path],
            ["info", card_path],
            ["at", card_path, str(SPIKE_INDEX - 1), "3"],
            ["at", card_path, "0", "64"],
        ]:
            proc = subprocess.run(
                [sys.executable, "-I", cold, *argv],
                capture_output=True, text=True, check=False,
            )
            print(f"  coldread {' '.join(argv[:1] + argv[2:])} "
                  f"exit={proc.returncode}")
            print("    " + proc.stdout.strip().replace("\n", "\n    "))
            if proc.returncode != 0:
                print(proc.stderr, file=sys.stderr)
                return 1
        bad_path = os.path.join(tmp, "bad.bcac")
        with open(bad_path, "wb") as fh:
            fh.write(b"nope")
        proc = subprocess.run(
            [sys.executable, "-I", cold, "verify", bad_path],
            capture_output=True, text=True, check=False,
        )
        print(f"  coldread verify corrupt-card exit={proc.returncode} "
              f"(non-zero expected): {proc.stderr.strip()}")
        assert proc.returncode != 0

    print("\nALL DEMO CHECKS PASSED")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
