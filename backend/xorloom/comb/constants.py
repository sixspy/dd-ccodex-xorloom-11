"""定长梳状块 COMB 帧常量 — 与 COBS/SLIP/分片位图无关。"""

from __future__ import annotations

COMB_MAGIC = b"COMB"
TOOTH_MAGIC = b"TOTH"
HEADER_FIXED_WIDTH = 32
MIN_BLOCK_WIDTH = 16
MAX_BLOCK_WIDTH = 4096
MAX_BUFFER_BYTES = 1_048_576
XOR_LANE_BYTES = 1

REGISTERED_BLACKBOX_VERSIONS = frozenset({1, 2, 3})
MAX_TOOTH_INDEX = 512

SCRAP_REASON_LABELS = {
    "width_overflow": "声明块宽大于缓冲",
    "negative_width": "负块宽",
    "xor_mismatch": "异或校验列错位",
    "tooth_overlap": "梳齿重叠双写",
    "half_stitch": "块间缝合半刀",
    "xor_truncated": "校验带截断",
    "endian_width": "端序块宽误读",
    "trailing_garbage": "尾随垃圾",
    "tooth_oob": "齿号越界",
    "version_unregistered": "版本未登记",
    "padding_lie": "对齐填充谎称",
    "boundary_break": "断在齿边界",
    "loom_contention": "双织机争用",
    "log_half_write": "织造日志半写",
    "thermal_over": "温升内存越阈",
}