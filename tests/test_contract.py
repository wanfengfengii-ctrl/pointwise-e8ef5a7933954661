"""Volume validation, canonicalization and card contract tests."""

import os
import struct
import sys
import unittest
import zlib

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from pointcard import at, make_card, verify_card  # noqa: E402
from pointcard.canonical import canonicalize, minimal_period  # noqa: E402
from pointcard.card import card_chunks  # noqa: E402
from pointcard.format import (  # noqa: E402
    CARD_ENTRY_SIZE,
    CARD_HEADER_SIZE,
    CARD_MAX_BYTES,
)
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
from pointcard.volume import VolumeError, parse_volume  # noqa: E402


def short_reader(data: bytes, cap: int):
    """Reader that always returns at most ``cap`` bytes per call."""

    def read(offset: int, k: int) -> bytes:
        return data[offset : offset + min(k, cap)]

    return read


class VolumeTests(unittest.TestCase):
    def setUp(self):
        self.good = simple_volume([(5, b"\x01\x02", b"\xaa\xbb")])

    def test_good_volume_parses(self):
        segs = parse_volume(bytes_reader(self.good))
        self.assertEqual(segs[0].count, 5)
        self.assertEqual(segs[0].pattern, b"\x01\x02")

    def test_short_reads_are_retried(self):
        segs = parse_volume(short_reader(self.good, 3))
        self.assertEqual(len(segs), 1)

    def test_rejections(self):
        for kind in ("magic", "count", "period", "truncate", "trailing", "crc"):
            with self.subTest(kind=kind):
                with self.assertRaises(VolumeError):
                    parse_volume(bytes_reader(tamper(self.good, kind)))

    def test_statefree_recovery(self):
        for kind in ("magic", "crc", "truncate"):
            self.assertIsNone(make_card(bytes_reader(tamper(self.good, kind))))
        card = make_card(bytes_reader(self.good))
        self.assertIsNotNone(card)

    def test_zero_point_count_rejected(self):
        # build_volume refuses zero counts itself, so hand-craft bytes.
        blob = b"BC01" + struct.pack("<H", 1) + struct.pack("<Q", 0)
        blob += struct.pack("<B", 1) + b"\x00\x01"
        blob += struct.pack("<I", zlib.crc32(blob))
        with self.assertRaises(VolumeError):
            parse_volume(bytes_reader(blob))

    def test_record_count_limits(self):
        with self.assertRaises(VolumeError):
            parse_volume(bytes_reader(b"BC01" + struct.pack("<H", 513)))
        with self.assertRaises(VolumeError):
            parse_volume(bytes_reader(b"BC01" + struct.pack("<H", 0)
                                      + struct.pack("<I", 0)))

    def test_total_point_cap(self):
        # 2^40 exactly is legal; one more must be rejected.
        legal = build_volume([(1 << 40, 1, b"\x09", b"\x00")])
        self.assertEqual(len(parse_volume(bytes_reader(legal))), 1)
        over = build_volume([((1 << 40) + 1, 1, b"\x09", b"\x00")])
        with self.assertRaises(VolumeError):
            parse_volume(bytes_reader(over))


class CanonicalTests(unittest.TestCase):
    def test_minimal_period(self):
        self.assertEqual(minimal_period(b"\x01\x02\x01\x02"), b"\x01\x02")
        self.assertEqual(minimal_period(b"\xab\xab\xab"), b"\xab")
        self.assertEqual(minimal_period(b"\x01\x02\x03"), b"\x01\x02\x03")

    def test_merges_equivalent_period_spellings(self):
        # Same 18-byte sequence, split with p=3 then a phase-aligned p=6
        # versus a single p=3 record.
        r1 = build_volume([
            (10, 3, b"\x00\xff\x11", b"\x00\x00\x00"),
            (8, 6, b"\xff\x11\x00\xff\x11\x00", b"\x01" * 6),
        ])
        r2 = build_volume([
            (18, 3, b"\x00\xff\x11", b"\x7f" * 3),
        ])
        self.assertEqual(make_card(bytes_reader(r1)),
                         make_card(bytes_reader(r2)))

    def test_phase_mismatch_blocks_merge(self):
        # A boundary whose phase does not line up must stay two segments.
        r1 = build_volume([
            (10, 3, b"\x00\xff\x11", b"\x00\x00\x00"),
            (8, 6, b"\x00\xff\x11\x00\xff\x11", b"\x01" * 6),
        ])
        r2 = build_volume([
            (18, 3, b"\x00\xff\x11", b"\x7f" * 3),
        ])
        self.assertNotEqual(make_card(bytes_reader(r1)),
                            make_card(bytes_reader(r2)))

    def test_different_a_sequences_differ(self):
        r1 = simple_volume([(10, b"\x00\xff", b"\x00\x00")])
        r2 = simple_volume([(10, b"\x00\xfe", b"\x00\x00")])
        self.assertNotEqual(make_card(bytes_reader(r1)),
                            make_card(bytes_reader(r2)))

    def test_spike_blocks_merge(self):
        segs = canonicalize(parse_volume(bytes_reader(
            build_volume(rated_volume_a()))))
        self.assertEqual(len(segs), 3)
        self.assertEqual(segs[1], (1, b"\x2a"))


class CardTests(unittest.TestCase):
    def test_example_00ff00ff(self):
        card = make_card(bytes_reader(simple_volume([(4, b"\x00\xff", b"\x30\x40")])))
        self.assertIsNotNone(card)
        self.assertEqual(at(bytes_reader(card), 1, 2), (b"\xff\x00", 255))

    def test_p2p_and_wrapping(self):
        card = make_card(bytes_reader(simple_volume([(10, b"\x05\x09\x02", b"\x00\x00\x00")])))
        window, p2p = at(bytes_reader(card), 0, 10)
        self.assertEqual(window, bytes([5, 9, 2, 5, 9, 2, 5, 9, 2, 5]))
        self.assertEqual(p2p, 9 - 2)

    def test_window_crosses_segments(self):
        card = make_card(bytes_reader(simple_volume([
            (3, b"\x0a", b"\x00"),
            (4, b"\x1e", b"\x01"),
        ])))
        self.assertEqual(at(bytes_reader(card), 2, 4),
                         (b"\x0a\x1e\x1e\x1e", 0x1e - 0x0a))

    def test_at_argument_validation(self):
        card = make_card(bytes_reader(simple_volume([(4, b"\x00\xff", b"\x30\x40")])))
        for i, n in [(-1, 1), (0, 0), (0, 65), (4, 1), (3, 3)]:
            with self.subTest(i=i, n=n):
                with self.assertRaises(ValueError):
                    at(bytes_reader(card), i, n)
        with self.assertRaises(ValueError):
            at(bytes_reader(card), True, 1)
        with self.assertRaises(ValueError):
            at(bytes_reader(card), 0, 2.0)

    def test_short_read_card_access(self):
        card = make_card(bytes_reader(simple_volume([(100, b"\x01\x02\x03", b"\x04\x05\x06")])))
        self.assertEqual(at(short_reader(card, 7), 50, 8)[0],
                         bytes(([1, 2, 3] * 30)[50:58]))

    def test_eight_kib_budget_under_max_segments(self):
        # 512 records => binary search + sequential tail stays within 8 KiB.
        records = [(7, (bytes([i % 256])), b"\x00") for i in range(512)]
        volume = build_volume([(c, 1, a, b) for c, a, b in records])
        card = make_card(bytes_reader(volume))
        self.assertIsNotNone(card)
        requested = []

        def read(offset: int, k: int) -> bytes:
            requested.append(k)
            return card[offset:offset + k]

        total_points = 512 * 7
        window, _ = at(read, total_points - 16, 16)
        self.assertEqual(len(window), 16)
        self.assertLessEqual(sum(requested), 8 * 1024)

    def test_card_chunks_capped_at_4kib(self):
        segs = canonicalize(parse_volume(bytes_reader(
            build_volume(rated_volume_a()))))
        pieces = list(card_chunks(segs))
        self.assertTrue(all(len(p) <= 4096 for p in pieces))

    def test_full_verify_accepts_and_rejects(self):
        card = make_card(bytes_reader(simple_volume([(4, b"\x00\xff", b"\x00\x01")])))
        self.assertEqual(verify_card(bytes_reader(card)), 4)
        with self.assertRaises(Exception):
            verify_card(bytes_reader(b"BCAC" + b"\x00" * 10))

    def test_rated_volumes_identical_cards_and_limits(self):
        card_a = make_card(bytes_reader(build_volume(rated_volume_a())))
        card_b = make_card(bytes_reader(build_volume(rated_volume_b())))
        self.assertIsNotNone(card_a)
        self.assertEqual(card_a, card_b)
        self.assertLessEqual(len(card_a), CARD_MAX_BYTES)
        self.assertEqual(verify_card(bytes_reader(card_a)), RATED_TOTAL)
        # Spike window.
        window, _ = at(bytes_reader(card_a), SPIKE_INDEX - 1, 3)
        self.assertEqual(window[1], 0x2A)
        # Header + compact directory: tiny compared with 2^38 points.
        self.assertLess(CARD_HEADER_SIZE + 3 * CARD_ENTRY_SIZE, 64 * 1024)


if __name__ == "__main__":
    unittest.main()
