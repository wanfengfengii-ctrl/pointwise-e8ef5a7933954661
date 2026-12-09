"""Binary layout constants for source volumes and point cards.

All multi-byte integers are little-endian.  The on-wire layouts are
part of the published contract; see ``CARD_FORMAT.md`` for the card
side.
"""

from __future__ import annotations

import struct

# --- Source volume ---------------------------------------------------------

VOLUME_MAGIC = b"BC01"
VOLUME_MAGIC_LEN = 4
COUNT_FMT = "<H"          # u16 record count
COUNT_SIZE = 2
POINT_COUNT_FMT = "<Q"    # u64 point count inside a record
POINT_COUNT_SIZE = 8
PERIOD_FMT = "<B"         # u8 period p
PERIOD_SIZE = 1
CRC_FMT = "<I"            # u32 CRC32
CRC_SIZE = 4

MAX_RECORDS = 512
MAX_PERIOD = 32
MAX_TOTAL_POINTS = 1 << 40

# --- Point card ------------------------------------------------------------

CARD_MAGIC = b"BCAC"
CARD_VERSION = 1
CARD_MAGIC_LEN = 4

# Header: magic(4) + version(1) + total_points(u64) + segment_count(u32)
CARD_HEADER_FMT = "<4sBQI"
CARD_HEADER_SIZE = struct.calcsize(CARD_HEADER_FMT)
assert CARD_HEADER_SIZE == 17

# Directory entry: start(u64) + count(u64) + period(u8) + pattern(32B)
CARD_ENTRY_FMT = "<QQB32s"
CARD_ENTRY_SIZE = struct.calcsize(CARD_ENTRY_FMT)
assert CARD_ENTRY_SIZE == 49

CARD_CRC_SIZE = 4
CARD_MAX_BYTES = 64 * 1024

# --- Windowed reads --------------------------------------------------------

WINDOW_MAX_READ_BYTES = 8 * 1024
AT_MAX_N = 64
