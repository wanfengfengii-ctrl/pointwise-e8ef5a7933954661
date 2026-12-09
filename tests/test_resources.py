"""Resource-budget tests for rated-volume card production.

Budget from the task, measured per single-process card make:

* wall clock <= 5 s
* tracemalloc peak *increment* <= 16 MiB
* card size <= 64 KiB
"""

import os
import sys
import time
import tracemalloc
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from pointcard import make_card  # noqa: E402
from pointcard.format import CARD_MAX_BYTES  # noqa: E402
from pointcard.readers import bytes_reader  # noqa: E402
from pointcard.synth import (  # noqa: E402
    RATED_TOTAL,
    build_volume,
    rated_volume_a,
    rated_volume_b,
)


class ResourceTests(unittest.TestCase):
    def test_rated_volume_budgets(self):
        for name, records in (("A", rated_volume_a()),
                              ("B", rated_volume_b())):
            volume = build_volume(records)
            # Warm imports/allocations are outside the measured increment.
            tracemalloc.start()
            baseline = tracemalloc.get_traced_memory()[0]
            t0 = time.perf_counter()
            card = make_card(bytes_reader(volume))
            elapsed = time.perf_counter() - t0
            _, peak = tracemalloc.get_traced_memory()
            tracemalloc.stop()

            with self.subTest(volume=name):
                self.assertIsNotNone(card)
                self.assertLessEqual(elapsed, 5.0)
                self.assertLessEqual(peak - baseline, 16 * 1024 * 1024)
                self.assertLessEqual(len(card), CARD_MAX_BYTES)
                # Sanity: no expansion of 2^38 points ever happened.
                self.assertLess(
                    peak - baseline, RATED_TOTAL // 256,
                    "memory suggests per-point expansion",
                )

    def test_cards_identical_for_identical_a(self):
        card_a = make_card(bytes_reader(build_volume(rated_volume_a())))
        card_b = make_card(bytes_reader(build_volume(rated_volume_b())))
        self.assertEqual(card_a, card_b)


if __name__ == "__main__":
    unittest.main()
