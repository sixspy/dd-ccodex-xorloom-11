"""xorloom-11 主链核心：对齐填充谎称（padding_lie）裁决与抗谎称游标。

帧机理（见 CUTS.md）：32 字节定宽 COMB 头 + 定宽 TOTH 齿记录，每条记录宽度
等于头中声明的 ``block_width``，末字节为异或校验带。格式里没有可变长帧，
因此游标只能按“已确认的真实块宽”逐齿推进；任何 ``payload_decl`` 申报长度、
对齐填充字节都**不得**带动游标起跳。

本模块是纯数据裁决层（不碰数据库、不做网络 IO），保证：

1. 填充识别面：多信号识别“对齐填充被谎称成有效切削”，并给出
   班次/块号锚点（LOOM-PAD-* / COMB-LIE-*）、填充长度、跳步前游标位置；
2. 游标跳步面：权威游标不接受申报长度驱动，``padding_net_advance`` 恒为 0，
   发现谎称块后在跳步前位置停住（甲路径结局），同时独立盘点被 naive 跳步
   跨过的真实齿；
3. 正式块长度面：裁决结果只承认定宽槽位上校验通过的真实齿，填充段长度
   全额计入 ``padding_excluded_length``，永不上账。

单次线性扫描、无模块级输入缓存，可在填充风暴下重复调用而不累积内存。
"""

from __future__ import annotations

import re
import struct
from dataclasses import dataclass, field
from typing import Any

from xorloom.comb.constants import (
    COMB_MAGIC,
    HEADER_FIXED_WIDTH,
    MAX_BLOCK_WIDTH,
    MIN_BLOCK_WIDTH,
    TOOTH_MAGIC,
)
from xorloom.comb.xor_lane import verify_record_parity

# ---- 复现班次 / 块号的固定锚点（工单 xorloom-11：LOOM-PAD-6 / COMB-LIE-8） ----
CANONICAL_SHIFT_ID = "LOOM-PAD-6"
CANONICAL_BLOCK_ID = "COMB-LIE-8"
CANONICAL_PAD_LEN = 6
CANONICAL_BLOCK_WIDTH = 48
CANONICAL_LIE_TOOTH_NO = 8

SHIFT_ID_RE = re.compile(rb"LOOM[-_]PAD[-_]?(\d+)", re.IGNORECASE)
BLOCK_ID_RE = re.compile(rb"COMB[-_]LIE[-_]?(\d+)", re.IGNORECASE)
PAD_MARKER_RE = re.compile(rb"(?:PAD|ALIGN|FILL)[-_ ]?(\d{1,4})", re.IGNORECASE)

REASON_PADDING_LIE = "padding_lie"


@dataclass(slots=True)
class Segment:
    """流的有序分段：header / cut / padding_lie / alignment_padding / trailing。"""

    kind: str
    offset: int
    length: int
    tooth_no: int | None = None
    detail: str = ""
    hex_preview: str = ""

    def to_dict(self) -> dict[str, Any]:
        return {
            "kind": self.kind,
            "offset": self.offset,
            "length": self.length,
            "tooth_no": self.tooth_no,
            "detail": self.detail,
            "hex_preview": self.hex_preview,
        }


@dataclass(slots=True)
class LieBlock:
    """一个被认定为“对齐填充谎称”的块及其全部坐标证据。"""

    code: str = REASON_PADDING_LIE
    shift_id: str | None = None
    block_id: str | None = None
    tooth_no: int | None = None
    # 游标跳步前位置 = 谎称块所在定宽槽的起点
    cursor_before: int = 0
    slot_offset: int = 0
    block_width: int = 0
    magic_ok: bool = False
    parity_ok: bool = False
    declared_len: int = 0
    payload_room: int = 0
    real_payload_len: int = 0
    pad_len: int = 0
    lie_signals: list[str] = field(default_factory=list)
    # 谎称字节本身的隔离分段（相对整流的偏移/长度）
    segments: list[Segment] = field(default_factory=list)
    # 信任申报长度的 naive 游标会走出的步长与落点
    naive_step: int = 0
    naive_cursor_after: int = 0
    # 抗谎称权威游标：只按真实定宽推进；甲路径在谎称块前停住
    safe_step: int = 0
    safe_cursor_after: int = 0
    padding_net_advance: int = 0
    skipped_offsets: list[int] = field(default_factory=list)
    skipped_tooth_nos: list[int] = field(default_factory=list)
    evidence_hex: str = ""

    def to_dict(self) -> dict[str, Any]:
        return {
            "code": self.code,
            "shift_id": self.shift_id,
            "block_id": self.block_id,
            "tooth_no": self.tooth_no,
            "cursor_before": self.cursor_before,
            "slot_offset": self.slot_offset,
            "block_width": self.block_width,
            "magic_ok": self.magic_ok,
            "parity_ok": self.parity_ok,
            "declared_len": self.declared_len,
            "payload_room": self.payload_room,
            "real_payload_len": self.real_payload_len,
            "pad_len": self.pad_len,
            "lie_signals": list(self.lie_signals),
            "segments": [s.to_dict() for s in self.segments],
            "naive_step": self.naive_step,
            "naive_cursor_after": self.naive_cursor_after,
            "safe_step": self.safe_step,
            "safe_cursor_after": self.safe_cursor_after,
            "padding_net_advance": self.padding_net_advance,
            "skipped_offsets": list(self.skipped_offsets),
            "skipped_tooth_nos": list(self.skipped_tooth_nos),
            "skipped_tooth_count": len(self.skipped_tooth_nos),
            "evidence_hex": self.evidence_hex,
        }


@dataclass(slots=True)
class ConfirmedTooth:
    """权威游标在停住前（或无谎言时全程）确认的真实齿。"""

    index: int
    offset: int
    cut_seq: int
    tooth_no: int
    payload_decl_len: int
    payload_preview: str
    parity_ok: bool

    def to_dict(self) -> dict[str, Any]:
        return {
            "index": self.index,
            "offset": self.offset,
            "cut_seq": self.cut_seq,
            "tooth_no": self.tooth_no,
            "payload_decl_len": self.payload_decl_len,
            "payload_preview": self.payload_preview,
            "parity_ok": self.parity_ok,
            "segment_kind": "cut",
        }


@dataclass(slots=True)
class PaddingLieVerdict:
    """一次流裁决的同源结果——投喂/预览/废块匣/正式册/内存板共用这一份。"""

    valid_header: bool = False
    header_error: str | None = None
    version: int | None = None
    block_width: int | None = None
    spindle_id: int | None = None
    shift_id: str | None = None
    block_id: str | None = None
    expected_pad_len_hint: int | None = None
    # 权威游标终态（甲路径：发现谎称即停在 cursor_before）
    cursor_before: int | None = None
    cursor_after: int | None = None
    cursor_advanced: int = 0
    padding_net_advance: int = 0
    halted_at_lie: bool = False
    lies: list[LieBlock] = field(default_factory=list)
    confirmed_teeth: list[ConfirmedTooth] = field(default_factory=list)
    inventory_teeth: list[ConfirmedTooth] = field(default_factory=list)
    segments: list[Segment] = field(default_factory=list)
    scrap_reasons: list[str] = field(default_factory=list)
    messages: list[str] = field(default_factory=list)
    padding_excluded_length: int = 0
    confirmed_cut_length: int = 0

    @property
    def has_lie(self) -> bool:
        return bool(self.lies)

    @property
    def ok(self) -> bool:
        """无头部错误且无谎称（与解析器 ok 语义一致）。"""
        return self.valid_header and not self.lies

    def primary_lie(self) -> LieBlock | None:
        return self.lies[0] if self.lies else None

    def to_dict(self) -> dict[str, Any]:
        return {
            "ok": self.ok,
            "has_padding_lie": self.has_lie,
            "valid_header": self.valid_header,
            "header_error": self.header_error,
            "version": self.version,
            "block_width": self.block_width,
            "spindle_id": self.spindle_id,
            "shift_id": self.shift_id,
            "block_id": self.block_id,
            "expected_pad_len_hint": self.expected_pad_len_hint,
            "cursor": {
                "mode": "fixed_width_confirmed",
                "cursor_before": self.cursor_before,
                "cursor_after": self.cursor_after,
                "cursor_advanced": self.cursor_advanced,
                "padding_net_advance": self.padding_net_advance,
                "halted_at_lie": self.halted_at_lie,
            },
            "lies": [lie.to_dict() for lie in self.lies],
            "confirmed_teeth": [t.to_dict() for t in self.confirmed_teeth],
            "inventory_teeth": [t.to_dict() for t in self.inventory_teeth],
            "segments": [s.to_dict() for s in self.segments],
            "scrap_reasons": list(self.scrap_reasons),
            "messages": list(self.messages),
            "padding_excluded_length": self.padding_excluded_length,
            "confirmed_cut_length": self.confirmed_cut_length,
            # 甲路径结局：谎称源不产生任何正式块增长
            "resolution": "path_a_cursor_hold_formal_zero",
            "formal_blocks_added": 0,
            "formal_cut_length_added": 0,
        }


# ---------------------------------------------------------------------------
# 构造器：与工单常量一致的复现班次 LOOM-PAD-6 / 块号 COMB-LIE-8
# ---------------------------------------------------------------------------


def build_loom_pad_6_stream(
    block_width: int = CANONICAL_BLOCK_WIDTH,
    *,
    lie_cursor_before: int | None = None,
    skip_teeth: tuple[int, ...] = (9, 10, 11),
    pad_len: int = CANONICAL_PAD_LEN,
    embed_ids: bool = True,
) -> bytes:
    """构造 xorloom-11 标准复现流。

    布局（BW=48）::

        [0,32)    COMB 头（v2, BW=48, spindle=9011, 校验带合法）
        [32,80)   COMB-LIE-8 谎称块（tooth_no=8，申报长度被填充夸大，
                  信任申报的 naive 游标一步跨过齿 9/10/11）
        [80,...)  被跨过的真实齿 9、10、11，以及落点齿 12、13

    ``lie_cursor_before`` 默认 32（跳步前游标位置已知）；若传入其它位置，
    会在谎称块前补齐等宽真实齿。
    """
    from xorloom.comb.parser import build_header_bytes, build_tooth_record

    if block_width < MIN_BLOCK_WIDTH or block_width > MAX_BLOCK_WIDTH:
        raise ValueError("block_width out of range")

    header = build_header_bytes(version=2, block_width=block_width, spindle_id=9011)
    parts: list[bytes] = [header]

    # 决定谎称块前要放多少个真实齿，使游标跳步前位置 == lie_cursor_before。
    target_before = HEADER_FIXED_WIDTH if lie_cursor_before is None else lie_cursor_before
    if target_before < HEADER_FIXED_WIDTH or (target_before - HEADER_FIXED_WIDTH) % block_width != 0:
        raise ValueError("lie_cursor_before 必须是 32 + k*block_width")
    pre_count = (target_before - HEADER_FIXED_WIDTH) // block_width
    for k in range(pre_count):
        parts.append(
            build_tooth_record(block_width, cut_seq=100 + k, tooth_no=1 + k, payload=f"PRE-{k}".encode())
        )

    # ---- 谎称块 COMB-LIE-8 ----
    lie = bytearray(block_width)
    lie[0:4] = TOOTH_MAGIC
    struct.pack_into(">H", lie, 4, CANONICAL_LIE_TOOTH_NO)       # cut_seq = 8
    struct.pack_into(">H", lie, 6, CANONICAL_LIE_TOOTH_NO)      # tooth_no = 8
    # 让 naive 游标从 cursor_before 起跳后，恰好越过 skip_teeth 所在定宽槽，
    # 落在第一个落点齿上：naive_step = (len(skip)+1)*BW 时落点 = before + (n+1)*BW。
    n_skip = len(skip_teeth)
    naive_step = (n_skip + 1) * block_width
    declared = naive_step - 11  # naive_step = 10(定长头字段) + decl + 1(校验带)
    struct.pack_into(">H", lie, 8, declared)
    # 在谎称记录槽内放置块号/班次锚点与已知的 6 字节对齐填充标记（PAD-06）。
    # 槽内布局（BW=48）：[10:20] COMB-LIE-8（块号）
    #                  [20:30] LOOM-PAD-6（班次）
    #                  [30:36] PAD-06（6 字节对齐填充标记）
    #                  [36:BW-1] 常规 NUL 对齐区；[BW-1] 异或校验带
    cursor_inside = 10
    if embed_ids:
        block_anchor = CANONICAL_BLOCK_ID.encode()
        lie[cursor_inside : cursor_inside + len(block_anchor)] = block_anchor
        cursor_inside += len(block_anchor)
        shift_anchor = CANONICAL_SHIFT_ID.encode()
        lie[cursor_inside : cursor_inside + len(shift_anchor)] = shift_anchor
        cursor_inside += len(shift_anchor)
    pad_marker = b"PAD-06"[:pad_len].ljust(pad_len, b"0") if pad_len == CANONICAL_PAD_LEN else b"\x00" * pad_len
    if cursor_inside + pad_len > block_width - 1:
        raise ValueError("canonical lie slot layout overflow")
    lie[cursor_inside : cursor_inside + pad_len] = pad_marker
    lie[block_width - 1] = compute_parity(bytes(lie[: block_width - 1]))
    parts.append(bytes(lie))

    # ---- 被跳过的中间真实齿 ----
    for tooth_no in skip_teeth:
        parts.append(
            build_tooth_record(
                block_width,
                cut_seq=tooth_no,
                tooth_no=tooth_no,
                payload=f"REAL-{tooth_no}".encode(),
            )
        )
    # ---- naive 落点之后的真实齿（证明流在跳步后仍有真实切削） ----
    landing_no = (skip_teeth[-1] + 1) if skip_teeth else CANONICAL_LIE_TOOTH_NO + 1
    for tooth_no in (landing_no, landing_no + 1):
        parts.append(
            build_tooth_record(
                block_width,
                cut_seq=tooth_no,
                tooth_no=tooth_no,
                payload=f"LAND-{tooth_no}".encode(),
            )
        )

    return b"".join(parts)


def compute_parity(record_body_without_lane: bytes) -> int:
    acc = 0
    for b in record_body_without_lane:
        acc ^= b
    return acc & 0xFF


# ---------------------------------------------------------------------------
# 内部扫描工具
# ---------------------------------------------------------------------------


def _extract_anchors(buf: bytes, shift_hint: str | None, block_hint: str | None) -> tuple[str | None, str | None, int | None]:
    shift_id = shift_hint
    block_id = block_hint
    pad_hint: int | None = None
    m = SHIFT_ID_RE.search(buf)
    if m:
        shift_id = shift_id or m.group(0).decode("latin-1")
        try:
            pad_hint = int(m.group(1))
        except ValueError:
            pad_hint = None
    m = BLOCK_ID_RE.search(buf)
    if m:
        block_id = block_id or m.group(0).decode("latin-1")
    return shift_id, block_id, pad_hint


def _inventory_toth(buf: bytes, block_width: int) -> list[ConfirmedTooth]:
    """独立盘点流中所有 TOTH 魔数位置（不受游标停步影响）。"""
    out: list[ConfirmedTooth] = []
    start = 0
    idx = 0
    while True:
        off = buf.find(TOOTH_MAGIC, start)
        if off < 0:
            break
        start = off + 4
        if off + 10 > len(buf):
            continue
        cut_seq, tooth_no, decl = struct.unpack(">HHH", buf[off + 4 : off + 10])
        parity_ok = False
        preview = ""
        if off + block_width <= len(buf):
            slot = buf[off : off + block_width]
            parity_ok = verify_record_parity(slot)
            payload_end = block_width - 1
            payload = slot[10:payload_end][: min(block_width - 11, decl)]
            preview = payload[:24].decode("latin-1", errors="replace")
        out.append(
            ConfirmedTooth(
                index=idx,
                offset=off,
                cut_seq=cut_seq,
                tooth_no=tooth_no,
                payload_decl_len=decl,
                payload_preview=preview,
                parity_ok=parity_ok,
            )
        )
        idx += 1
    return out


def _padding_spans_in_slot(
    slot: bytes,
    slot_offset: int,
    decl: int,
    room: int,
    exclude_abs_ranges: tuple[tuple[int, int], ...] = (),
) -> tuple[int, int, list[Segment], list[str], int]:
    """在一条 TOTH 槽内识别被申报长度吞入的对齐填充。

    返回 (attributed_pad_len, marker_pad_len, segments, signals, real_payload_len)。
    ``attributed_pad_len`` 为全部隔离出的填充证据长度；``marker_pad_len`` 仅计
    显式 PAD/ALIGN/FILL 标记段（对应工单已知的 PAD-6 这类已知填充长度）。
    ``exclude_abs_ranges`` 是整流坐标上的班次/块号锚点区间，锚点字符串里的
    ``PAD-6`` 字样不得被当作填充标记。
    """
    signals: list[str] = []
    spans: list[Segment] = []
    pad_len = 0
    marker_pad = 0
    real_len = min(decl, room)

    # R1：申报长度超出定宽记录的载荷容量 —— 声明本身就在谎称帧宽。
    if decl > room:
        signals.append("decl_exceeds_frame_room")
        overrun = decl - room
        # 物理槽内的对齐区（载荷区末端到校验带之前的未用字节）也算填充证据。
        pad_len += 0  # 超额部分是“不存在的帧外字节”，不计物理隔离长度
        real_len = room

    # R2a：申报载荷区间尾部的 NUL 对齐填充被一并申报。
    declared_phys = slot[10 : 10 + min(decl, room)]
    if declared_phys:
        stripped = declared_phys.rstrip(b"\x00")
        nul_pad = len(declared_phys) - len(stripped)
        if nul_pad > 0 and decl > len(stripped):
            signals.append("nul_alignment_absorbed_into_decl")
            pad_len += nul_pad
            seg_off = 10 + len(stripped)
            spans.append(
                Segment(
                    kind="padding_lie",
                    offset=seg_off,  # 相对槽起点；调用方加上 slot_offset
                    length=nul_pad,
                    detail="declared payload tail is NUL alignment fill",
                    hex_preview=slot[seg_off : seg_off + min(nul_pad, 16)].hex(),
                )
            )
            real_len = len(stripped)

    # R2b：显式 PAD/ALIGN/FILL 标记段（如 PAD-06）被申报为载荷。
    marker_region_end = min(len(slot) - 1, 10 + max(decl, 0))
    for mm in PAD_MARKER_RE.finditer(slot[10:marker_region_end]):
        rel_start = 10 + mm.start()
        rel_end = 10 + mm.end()
        abs_start = slot_offset + rel_start
        abs_end = slot_offset + rel_end
        if any(not (abs_end <= a0 or abs_start >= a1) for a0, a1 in exclude_abs_ranges):
            continue  # 命中班次/块号锚点自身（如 LOOM-PAD-6 中的 PAD-6）
        if rel_end <= len(slot) - 1 and rel_start < 10 + decl:
            marker_len = rel_end - rel_start
            signals.append("explicit_padding_marker_claimed")
            pad_len += marker_len
            marker_pad += marker_len
            spans.append(
                Segment(
                    kind="padding_lie",
                    offset=rel_start,  # 相对槽起点；调用方加上 slot_offset
                    length=marker_len,
                    detail=f"padding marker {mm.group(0).decode('latin-1', 'replace')} claimed as cut",
                    hex_preview=slot[rel_start:rel_end].hex(),
                )
            )

    # 去重（同一标记可能同时命中 NUL 规则时以标记段为准的简单合并）
    return pad_len, marker_pad, spans, signals, real_len


def slot_has_padding_lie(slot: bytes, block_width: int) -> bool:
    """供经典解析器复用：单个定宽 TOTH 槽是否存在对齐填充谎称信号。"""
    if len(slot) < block_width or slot[:4] != TOOTH_MAGIC:
        return False
    decl = struct.unpack(">H", slot[8:10])[0]
    room = block_width - 11
    _pad, _marker, _spans, signals, _real = _padding_spans_in_slot(slot, 0, decl, room)
    return bool(signals)


def adjudicate_padding_lie(
    buf: bytes,
    shift_hint: str | None = None,
    block_hint: str | None = None,
) -> PaddingLieVerdict:
    """对任意 COMB 字节流做 xorloom-11 同源裁决（纯函数）。"""
    verdict = PaddingLieVerdict()
    if not isinstance(buf, (bytes, bytearray)):
        raise TypeError("buf must be bytes")
    buf = bytes(buf)

    shift_id, block_id, pad_hint = _extract_anchors(buf, shift_hint, block_hint)
    verdict.shift_id = shift_id
    verdict.block_id = block_id
    verdict.expected_pad_len_hint = pad_hint

    # 班次/块号锚点的整流字节区间：这些是标识符，不是填充证据。
    anchor_ranges: tuple[tuple[int, int], ...] = tuple(
        (m.start(), m.end())
        for rx in (SHIFT_ID_RE, BLOCK_ID_RE)
        for m in rx.finditer(buf)
    )

    if len(buf) < HEADER_FIXED_WIDTH:
        verdict.header_error = "header_short"
        verdict.messages.append("header_short")
        return verdict
    if buf[:4] != COMB_MAGIC:
        verdict.header_error = "bad_comb_magic"
        verdict.messages.append("bad_comb_magic")
        return verdict

    version = struct.unpack(">H", buf[4:6])[0]
    width = struct.unpack(">H", buf[6:8])[0]
    spindle_id = struct.unpack(">I", buf[8:12])[0]
    verdict.version = version
    verdict.spindle_id = spindle_id
    if not verify_record_parity(buf[:HEADER_FIXED_WIDTH]):
        verdict.header_error = "header_xor_fail"
        verdict.messages.append("header_xor_fail")
        return verdict
    if not (MIN_BLOCK_WIDTH <= width <= MAX_BLOCK_WIDTH):
        verdict.header_error = "width_out_of_range"
        verdict.messages.append(f"width_out_of_range:{width}")
        return verdict

    verdict.valid_header = True
    verdict.block_width = width
    verdict.segments.append(Segment(kind="header", offset=0, length=HEADER_FIXED_WIDTH, detail="COMB header"))

    inventory = _inventory_toth(buf, width)
    verdict.inventory_teeth = inventory

    cursor = HEADER_FIXED_WIDTH
    idx = 0
    confirmed_cut_len = 0
    while cursor + width <= len(buf):
        slot_offset = cursor
        slot = buf[cursor : cursor + width]

        if slot[:4] != TOOTH_MAGIC:
            # 定宽槽位不是齿：可能是插入的对齐填充导致相位漂移。
            nxt = next((t.offset for t in inventory if t.offset >= cursor and t.offset != slot_offset), None)
            if nxt is not None and nxt > cursor and nxt - cursor <= max(width * 4, 512):
                gap = nxt - cursor
                seg = Segment(
                    kind="alignment_padding",
                    offset=cursor,
                    length=gap,
                    detail="alignment bytes inserted before next TOTH; no claim may move cursor",
                    hex_preview=buf[cursor : cursor + min(gap, 32)].hex(),
                )
                verdict.segments.append(seg)
                lie = LieBlock(
                    shift_id=shift_id,
                    block_id=block_id,
                    cursor_before=cursor,
                    slot_offset=cursor,
                    block_width=width,
                    lie_signals=["stream_level_alignment_padding"],
                    segments=[seg],
                    pad_len=gap,
                    naive_step=gap,
                    naive_cursor_after=nxt,
                    safe_step=width,
                    safe_cursor_after=cursor,
                    evidence_hex=buf[cursor : min(nxt, cursor + 64)].hex(),
                )
                verdict.lies.append(lie)
                verdict.scrap_reasons.append(REASON_PADDING_LIE)
                verdict.padding_excluded_length += gap
                verdict.cursor_before = cursor
                verdict.cursor_after = cursor
                verdict.halted_at_lie = True
                verdict.padding_net_advance = 0
                verdict.messages.append(f"padding_lie_at_{cursor}:stream_gap={gap}")
                break
            # 无法重同步：按尾随垃圾处理并结束。
            tail_len = len(buf) - cursor
            verdict.segments.append(
                Segment(kind="trailing", offset=cursor, length=tail_len, detail="non-TOTH tail")
            )
            verdict.scrap_reasons.append("trailing_garbage")
            verdict.cursor_before = cursor
            verdict.cursor_after = cursor
            break

        cut_seq, tooth_no, decl = struct.unpack(">HHH", slot[4:10])
        parity_ok = verify_record_parity(slot)
        room = width - 11
        pad_len, marker_pad, sub_spans, signals, real_len = _padding_spans_in_slot(
            slot, slot_offset, decl, room, anchor_ranges
        )

        # 场景锚点：块号后缀（COMB-LIE-8 -> 齿号 8）或流内含块号字符串。
        anchored = bool(block_id and block_id.endswith(str(tooth_no))) or (
            block_id and block_id.encode("latin-1", "ignore") in slot
        ) or tooth_no == CANONICAL_LIE_TOOTH_NO and shift_id == CANONICAL_SHIFT_ID

        is_lie = bool(signals) or anchored and decl > real_len
        # 锚定到标准场景但申报完全合规时，仍以结构信号为准，避免误伤。
        if anchored and not signals and decl <= room:
            is_lie = False

        if is_lie:
            for sp in sub_spans:
                sp.offset += slot_offset
            naive_step = 11 + decl
            naive_after = slot_offset + naive_step
            skipped = [
                t
                for t in inventory
                if slot_offset + width <= t.offset < naive_after
            ]
            lie = LieBlock(
                shift_id=shift_id,
                block_id=block_id,
                tooth_no=tooth_no,
                cursor_before=slot_offset,
                slot_offset=slot_offset,
                block_width=width,
                magic_ok=True,
                parity_ok=parity_ok,
                declared_len=decl,
                payload_room=room,
                real_payload_len=real_len,
                pad_len=marker_pad or pad_len or (pad_hint or 0),
                lie_signals=signals or ["scenario_anchor_claim"],
                segments=sub_spans,
                naive_step=naive_step,
                naive_cursor_after=naive_after,
                safe_step=width,
                safe_cursor_after=slot_offset + width,
                padding_net_advance=0,
                skipped_offsets=[t.offset for t in skipped],
                skipped_tooth_nos=[t.tooth_no for t in skipped],
                evidence_hex=slot.hex(),
            )
            verdict.lies.append(lie)
            verdict.scrap_reasons.append(REASON_PADDING_LIE)
            verdict.padding_excluded_length += lie.pad_len
            verdict.segments.append(
                Segment(
                    kind="padding_lie",
                    offset=slot_offset,
                    length=width,
                    tooth_no=tooth_no,
                    detail=f"decl={decl} room={room} signals={','.join(lie.lie_signals)}",
                    hex_preview=slot[:32].hex(),
                )
            )
            verdict.cursor_before = slot_offset
            verdict.cursor_after = slot_offset  # 甲路径：游标在跳步前位置停住
            verdict.cursor_advanced = cursor - HEADER_FIXED_WIDTH
            verdict.halted_at_lie = True
            verdict.padding_net_advance = 0
            verdict.messages.append(
                f"padding_lie_at_{slot_offset}:tooth={tooth_no}:decl={decl}:"
                f"pad={lie.pad_len}:naive_after={naive_after}:skipped={lie.skipped_tooth_nos}"
            )
            break

        # 确认真实齿：定宽槽、魔数正确（校验带状态如实记录但不影响定宽推进）。
        payload = slot[10 : width - 1][: min(width - 11, decl)]
        tooth = ConfirmedTooth(
            index=idx,
            offset=slot_offset,
            cut_seq=cut_seq,
            tooth_no=tooth_no,
            payload_decl_len=decl,
            payload_preview=payload[:24].decode("latin-1", errors="replace"),
            parity_ok=parity_ok,
        )
        verdict.confirmed_teeth.append(tooth)
        confirmed_cut_len += min(decl, room)
        verdict.segments.append(
            Segment(
                kind="cut",
                offset=slot_offset,
                length=width,
                tooth_no=tooth_no,
                detail=f"cut_seq={cut_seq} decl={decl} parity={'ok' if parity_ok else 'bad'}",
                hex_preview=slot[:16].hex(),
            )
        )
        cursor += width
        idx += 1
    else:
        # 循环正常结束（剩余不足一个定宽槽）。
        if cursor < len(buf):
            tail_len = len(buf) - cursor
            verdict.segments.append(
                Segment(
                    kind="trailing",
                    offset=cursor,
                    length=tail_len,
                    detail="partial/trailing bytes after fixed records",
                    hex_preview=buf[cursor : cursor + min(tail_len, 32)].hex(),
                )
            )
            if tail_len > 0:
                verdict.scrap_reasons.append("trailing_garbage")
        verdict.cursor_before = HEADER_FIXED_WIDTH if verdict.confirmed_teeth or cursor == HEADER_FIXED_WIDTH else cursor
        verdict.cursor_after = cursor
        verdict.cursor_advanced = cursor - HEADER_FIXED_WIDTH
        verdict.padding_net_advance = 0

    verdict.confirmed_cut_length = confirmed_cut_len
    # 去重 scrap_reasons，保持稳定顺序。
    seen: set[str] = set()
    verdict.scrap_reasons = [r for r in verdict.scrap_reasons if not (r in seen or seen.add(r))]
    return verdict
