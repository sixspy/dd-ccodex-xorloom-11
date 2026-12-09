"""异或校验带（parity lane）计算与核验。"""

from __future__ import annotations

from dataclasses import dataclass


def xor_fold_bytes(data: bytes) -> int:
    acc = 0
    for b in data:
        acc ^= b
    return acc & 0xFF


def compute_lane_parity(record_body_without_lane: bytes) -> int:
    return xor_fold_bytes(record_body_without_lane)


def verify_record_parity(record: bytes, lane_offset: int | None = None) -> bool:
    if len(record) < 2:
        return False
    off = lane_offset if lane_offset is not None else len(record) - 1
    if off < 0 or off >= len(record):
        return False
    expected = compute_lane_parity(record[:off])
    return expected == record[off]


@dataclass(slots=True)
class XorLaneReport:
    ok: bool
    expected: int
    actual: int
    lane_index: int


def diagnose_xor_lane(record: bytes, lane_offset: int | None = None) -> XorLaneReport:
    off = lane_offset if lane_offset is not None else len(record) - 1
    if off < 0 or off >= len(record):
        return XorLaneReport(False, 0, 0, off)
    expected = compute_lane_parity(record[:off])
    actual = record[off]
    return XorLaneReport(expected == actual, expected, actual, off)


def xor_lane_over_buffer(chunks: list[bytes]) -> bytes:
    """多段拼接后逐字节异或折叠，供温升内存板采样。"""
    if not chunks:
        return b""
    max_len = max(len(c) for c in chunks)
    out = bytearray(max_len)
    for ch in chunks:
        for i, b in enumerate(ch):
            out[i] ^= b
    return bytes(out)


def repair_lane_inplace(buf: bytearray, record_width: int) -> int:
    """仅重算每条记录末字节校验（不修载荷），返回修补条数。"""
    if record_width < 2:
        return 0
    fixed = 0
    for start in range(0, len(buf) - record_width + 1, record_width):
        end_lane = start + record_width - 1
        body = buf[start:end_lane]
        buf[end_lane] = compute_lane_parity(body)
        fixed += 1
    return fixed