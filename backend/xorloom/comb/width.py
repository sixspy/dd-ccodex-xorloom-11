"""块宽读取与梳齿游标推进。"""

from __future__ import annotations

import struct
from dataclasses import dataclass

from xorloom.comb.constants import (
    HEADER_FIXED_WIDTH,
    MAX_BLOCK_WIDTH,
    MAX_BUFFER_BYTES,
    MIN_BLOCK_WIDTH,
)


@dataclass(slots=True)
class WidthCursor:
    offset: int = 0
    block_width: int = HEADER_FIXED_WIDTH
    total_bytes: int = 0

    def remaining(self) -> int:
        return max(0, self.total_bytes - self.offset)

    def can_read_record(self) -> bool:
        return self.remaining() >= self.block_width

    def advance_one_record(self) -> int:
        if not self.can_read_record():
            return -1
        self.offset += self.block_width
        return self.offset


def read_block_width_be(header_slice: bytes, endian: str = "big") -> int:
    if len(header_slice) < 8:
        raise ValueError("header_too_short")
    fmt = ">H" if endian == "big" else "<H"
    width = struct.unpack(fmt, header_slice[6:8])[0]
    return int(width)


def validate_block_width(width: int, buffer_cap: int = MAX_BUFFER_BYTES) -> tuple[bool, str | None]:
    if width < 0:
        return False, "negative_width"
    if width == 0:
        return False, "zero_width"
    if width < MIN_BLOCK_WIDTH:
        return False, "width_too_small"
    if width > MAX_BLOCK_WIDTH:
        return False, "width_overflow"
    if width > buffer_cap:
        return False, "width_exceeds_buffer"
    return True, None


def records_fit_buffer(block_width: int, buffer_len: int, include_header: bool = True) -> int:
    """可完整容纳的定长记录条数（含可选首条梳状头）。"""
    if block_width <= 0 or buffer_len <= 0:
        return 0
    usable = buffer_len
    if include_header and usable >= HEADER_FIXED_WIDTH:
        usable -= HEADER_FIXED_WIDTH
        header_width = block_width
        if header_width > buffer_len:
            return 0
    count = usable // block_width
    return count


def align_cursor_to_block(cursor: WidthCursor) -> WidthCursor:
    bw = cursor.block_width
    if bw <= 0:
        return cursor
    rem = cursor.offset % bw
    if rem != 0:
        cursor.offset += bw - rem
    return cursor


def declared_vs_effective_payload(block_width: int, header_bytes: int = 10, xor_lane: int = 1) -> int:
    return max(0, block_width - header_bytes - xor_lane)