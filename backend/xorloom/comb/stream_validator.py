"""梳状流.validator — 十五类畸形迹象离线扫描。"""

from __future__ import annotations

import struct
from dataclasses import dataclass, field

from xorloom.comb.constants import COMB_MAGIC, HEADER_FIXED_WIDTH, MAX_BUFFER_BYTES, TOOTH_MAGIC
from xorloom.comb.width import validate_block_width, WidthCursor
from xorloom.comb.xor_lane import diagnose_xor_lane, verify_record_parity
from xorloom.spindle.version_gate import gate_header_version


@dataclass(slots=True)
class ValidatorFinding:
    code: str
    offset: int
    detail: str


@dataclass(slots=True)
class StreamReport:
    findings: list[ValidatorFinding] = field(default_factory=list)

    def add(self, code: str, offset: int, detail: str) -> None:
        self.findings.append(ValidatorFinding(code=code, offset=offset, detail=detail))

    @property
    def ok(self) -> bool:
        return len(self.findings) == 0


def scan_width_overflow(buf: bytes, cap: int = MAX_BUFFER_BYTES) -> StreamReport:
    rep = StreamReport()
    if len(buf) < HEADER_FIXED_WIDTH:
        rep.add("header_short", 0, "missing comb header")
        return rep
    width = struct.unpack(">H", buf[6:8])[0]
    ok, reason = validate_block_width(width, buffer_cap=min(cap, len(buf)))
    if not ok:
        rep.add(reason or "width_bad", 6, f"declared={width}")
    return rep


def scan_negative_width(buf: bytes) -> StreamReport:
    rep = StreamReport()
    if len(buf) >= 8:
        signed = struct.unpack(">h", buf[6:8])[0]
        if signed < 0:
            rep.add("negative_width", 6, f"signed={signed}")
    return rep


def scan_xor_lane_shift(buf: bytes, block_width: int) -> StreamReport:
    rep = StreamReport()
    for start in range(0, len(buf) - block_width + 1, block_width):
        chunk = buf[start : start + block_width]
        if chunk[:4] in (COMB_MAGIC, TOOTH_MAGIC):
            if not verify_record_parity(chunk, lane_offset=block_width - 2):
                diag = diagnose_xor_lane(chunk)
                if diag.ok:
                    rep.add("xor_lane_shift", start, "lane moved inward")
    return rep


def scan_tooth_overlap(buf: bytes, block_width: int, header_skip: int = HEADER_FIXED_WIDTH) -> StreamReport:
    rep = StreamReport()
    seen: set[int] = set()
    off = header_skip
    while off + block_width <= len(buf):
        chunk = buf[off : off + block_width]
        if chunk[:4] == TOOTH_MAGIC:
            tooth_no = struct.unpack(">H", chunk[6:8])[0]
            if tooth_no in seen:
                rep.add("tooth_overlap", off, f"tooth={tooth_no}")
            seen.add(tooth_no)
        off += block_width
    return rep


def scan_half_stitch(buf: bytes, block_width: int) -> StreamReport:
    rep = StreamReport()
    if len(buf) % block_width != HEADER_FIXED_WIDTH % block_width:
        if (len(buf) - HEADER_FIXED_WIDTH) % block_width != 0:
            rep.add("half_stitch", len(buf) - 1, "tail partial record")
    return rep


def scan_xor_truncated(buf: bytes, block_width: int) -> StreamReport:
    rep = StreamReport()
    tail = (len(buf) - HEADER_FIXED_WIDTH) % block_width
    if 0 < tail < block_width:
        rep.add("xor_truncated", len(buf) - tail, f"partial={tail}")
    return rep


def scan_endian_width(buf: bytes) -> StreamReport:
    rep = StreamReport()
    if len(buf) >= 8:
        be = struct.unpack(">H", buf[6:8])[0]
        le = struct.unpack("<H", buf[6:8])[0]
        if be != le and be > MAX_BUFFER_BYTES and le < MAX_BUFFER_BYTES:
            rep.add("endian_width", 6, f"be={be} le={le}")
    return rep


def scan_trailing_garbage(buf: bytes, block_width: int) -> StreamReport:
    rep = StreamReport()
    cursor = WidthCursor(offset=HEADER_FIXED_WIDTH, block_width=block_width, total_bytes=len(buf))
    while cursor.can_read_record():
        cursor.advance_one_record()
    if cursor.offset < len(buf):
        rep.add("trailing_garbage", cursor.offset, f"len={len(buf) - cursor.offset}")
    return rep


def scan_tooth_oob(buf: bytes, block_width: int, max_tooth: int = 512) -> StreamReport:
    rep = StreamReport()
    off = HEADER_FIXED_WIDTH
    while off + block_width <= len(buf):
        chunk = buf[off : off + block_width]
        if chunk[:4] == TOOTH_MAGIC:
            tooth_no = struct.unpack(">H", chunk[6:8])[0]
            if tooth_no > max_tooth:
                rep.add("tooth_oob", off, f"tooth={tooth_no}")
        off += block_width
    return rep


def scan_version(buf: bytes) -> StreamReport:
    rep = StreamReport()
    if len(buf) >= 6:
        ver = struct.unpack(">H", buf[4:6])[0]
        ok, reason = gate_header_version(ver)
        if not ok:
            rep.add(reason, 4, f"ver={ver}")
    return rep


def scan_padding_lie(buf: bytes, block_width: int) -> StreamReport:
    rep = StreamReport()
    off = HEADER_FIXED_WIDTH
    while off + block_width <= len(buf):
        chunk = buf[off : off + block_width]
        if chunk[:4] == TOOTH_MAGIC:
            decl = struct.unpack(">H", chunk[8:10])[0]
            payload_room = block_width - 11
            if decl > payload_room:
                rep.add("padding_lie", off, f"decl={decl} room={payload_room}")
        off += block_width
    return rep


def scan_boundary_break(buf: bytes, block_width: int) -> StreamReport:
    rep = StreamReport()
    body = len(buf) - HEADER_FIXED_WIDTH
    if body > 0 and body % block_width != 0:
        rep.add("boundary_break", HEADER_FIXED_WIDTH + body, "partial tooth body")
    return rep


def full_scan(buf: bytes, buffer_cap: int = MAX_BUFFER_BYTES) -> StreamReport:
    """聚合扫描 — 测试与预览页共用。"""
    merged = StreamReport()
    parts = [
        scan_width_overflow(buf, cap=buffer_cap),
        scan_negative_width(buf),
        scan_version(buf),
    ]
    if len(buf) >= HEADER_FIXED_WIDTH and buf[:4] == COMB_MAGIC:
        block_width = struct.unpack(">H", buf[6:8])[0]
        parts.extend(
            [
                scan_tooth_overlap(buf, block_width),
                scan_half_stitch(buf, block_width),
                scan_xor_truncated(buf, block_width),
                scan_endian_width(buf),
                scan_trailing_garbage(buf, block_width),
                scan_tooth_oob(buf, block_width),
                scan_padding_lie(buf, block_width),
                scan_boundary_break(buf, block_width),
                scan_xor_lane_shift(buf, block_width),
            ]
        )
    for part in parts:
        merged.findings.extend(part.findings)
    return merged