"""Contract tests for the vendored bandcopy.pack helper."""

import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from bandcopy import MAX_PIECE, pack  # noqa: E402


class PackTests(unittest.TestCase):
    def test_empty_input(self):
        self.assertEqual(list(pack(iter([]))), [])

    def test_small_pieces_packed_together(self):
        chunks = [b"a" * 10, b"b" * 20, b"c" * 1]
        out = list(pack(iter(chunks)))
        self.assertEqual(b"".join(out), b"".join(chunks))
        self.assertEqual(out, [b"a" * 10 + b"b" * 20 + b"c"])
        self.assertTrue(all(len(p) <= MAX_PIECE for p in out))

    def test_single_pass_lazy(self):
        pulled = []

        def gen():
            for i in range(5):
                pulled.append(i)
                yield bytes([i]) * 100

        it = pack(gen())
        self.assertEqual(pulled, [])  # nothing consumed before first next()
        # Pieces are buffered until 4 KiB or end; consuming the iterator
        # once must still visit every input exactly once.
        out = list(it)
        self.assertEqual(pulled, list(range(5)))
        self.assertEqual(b"".join(out), b"".join(bytes([i]) * 100
                                                  for i in range(5)))

    def test_never_exceeds_4kib(self):
        source = [bytes([i % 251]) * 3000 for i in range(10)]
        out = list(pack(iter(source)))
        self.assertTrue(all(isinstance(p, bytes) for p in out))
        self.assertTrue(all(len(p) <= MAX_PIECE for p in out))
        self.assertEqual(b"".join(out), b"".join(source))

    def test_combines_then_splits_exactly(self):
        source = [b"x" * 3000, b"y" * 3000]
        out = list(pack(iter(source)))
        self.assertEqual([len(p) for p in out], [4096, 1904])
        self.assertEqual(b"".join(out), b"x" * 3000 + b"y" * 3000)

    def test_boundary_size_emitted_immediately(self):
        out = list(pack(iter([b"q" * MAX_PIECE, b"r"])))
        self.assertEqual(b"".join(out), b"q" * MAX_PIECE + b"r")
        self.assertTrue(all(len(p) <= MAX_PIECE for p in out))

    def test_oversized_single_piece_split(self):
        out = list(pack(iter([b"z" * 9000])))
        self.assertEqual([len(p) for p in out], [4096, 4096, 808])

    def test_rejects_non_bytes_and_bare_buffer(self):
        with self.assertRaises(TypeError):
            list(pack(iter([b"ok", "nope"])))  # type: ignore[list-item]
        with self.assertRaises(TypeError):
            list(pack(b"abc"))
        with self.assertRaises(TypeError):
            list(pack(bytearray(b"abc")))


if __name__ == "__main__":
    unittest.main()
