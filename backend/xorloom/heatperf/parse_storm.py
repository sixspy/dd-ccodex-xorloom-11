"""填充风暴下的解析性能与内存稳定性计量（xorloom-11 第二目标）。

要求：填充字节再多，裁决/解析都是单次线性扫描；重复风暴调用不得让进程内存
随谎称填充持续上涨。本模块用 ``time.perf_counter`` 计时、``tracemalloc``
观测分波次当前占用、``resource.ru_maxrss`` 取进程 RSS 峰值，输出可被
``/api/heat/parse-storm`` 与测试直接消费的报告。
"""

from __future__ import annotations

import gc
import resource
import struct
import time
import tracemalloc
from typing import Any

from xorloom.comb.constants import TOOTH_MAGIC
from xorloom.comb.parser import build_header_bytes, build_tooth_record, parse_comb_buffer
from xorloom.comb.padding_lie import adjudicate_padding_lie
from xorloom.comb.xor_lane import compute_lane_parity

DEFAULT_BLOCK_WIDTH = 48


def _lie_slot(block_width: int, tooth_no: int, pad_len: int = 6) -> bytes:
    """构造一条 R1 谎称槽：申报长度远超定宽容量，槽内带 PAD 标记。"""
    rec = bytearray(block_width)
    rec[0:4] = TOOTH_MAGIC
    struct.pack_into(">H", rec, 4, tooth_no)
    struct.pack_into(">H", rec, 6, tooth_no)
    decl = (tooth_no * 37) & 0xFFFF or block_width * 4
    struct.pack_into(">H", rec, 8, decl if decl > block_width - 11 else block_width * 4)
    marker = b"PAD-06"[:pad_len].ljust(pad_len, b"0")
    rec[10 : 10 + pad_len] = marker
    rec[block_width - 1] = compute_lane_parity(bytes(rec[: block_width - 1]))
    return bytes(rec)


def build_storm_buffer(
    lie_records: int = 2000,
    clean_records: int = 64,
    block_width: int = DEFAULT_BLOCK_WIDTH,
) -> bytes:
    parts = [build_header_bytes(version=2, block_width=block_width, spindle_id=9011)]
    for n in range(1, lie_records + 1):
        parts.append(_lie_slot(block_width, tooth_no=1000 + (n % 400)))
    for n in range(1, clean_records + 1):
        parts.append(build_tooth_record(block_width, cut_seq=n, tooth_no=2000 + n, payload=f"STORM-{n}".encode()))
    return b"".join(parts)


def run_storm(
    rounds: int = 24,
    lie_records: int = 2000,
    clean_records: int = 32,
    block_width: int = DEFAULT_BLOCK_WIDTH,
    memory_growth_limit_kb: int = 4096,
    per_round_max_ms: float = 500.0,
) -> dict[str, Any]:
    """跑多轮填充风暴，返回性能/内存报告（纯函数式计量，不写库）。"""
    rounds = max(1, int(rounds))
    buf = build_storm_buffer(lie_records=lie_records, clean_records=clean_records, block_width=block_width)
    bytes_per_round = len(buf)

    # 预热（含首次导入/分配），不计入计时与内存波次。
    warm_v = adjudicate_padding_lie(buf)
    warm_p = parse_comb_buffer(buf)
    assert warm_v.has_lie and warm_p.scrap_reasons

    gc.collect()
    tracemalloc.start()
    wave_current_kb: list[float] = []
    per_round_ms: list[float] = []
    started = time.perf_counter()
    for r in range(rounds):
        t0 = time.perf_counter()
        verdict = adjudicate_padding_lie(buf)
        parsed = parse_comb_buffer(buf)
        # 结果必须稳定可用（防止被优化掉或异常静默）。
        if not verdict.has_lie or "padding_lie" not in parsed.scrap_reasons:
            raise RuntimeError("storm adjudication lost padding_lie signal")
        per_round_ms.append((time.perf_counter() - t0) * 1000.0)
        if rounds >= 4 and (r + 1) % max(1, rounds // 4) == 0:
            gc.collect()
            current, _peak = tracemalloc.get_traced_memory()
            wave_current_kb.append(round(current / 1024.0, 2))
    total_ms = (time.perf_counter() - started) * 1000.0
    _current, peak_traced = tracemalloc.get_traced_memory()
    tracemalloc.stop()

    rss_kb = int(resource.getrusage(resource.RUSAGE_SELF).ru_maxrss)  # Linux: KiB
    memory_growth_kb = round(max(wave_current_kb) - min(wave_current_kb), 2) if wave_current_kb else 0.0
    max_round_ms = round(max(per_round_ms), 3)
    avg_round_ms = round(total_ms / rounds, 3)
    stable = memory_growth_kb <= memory_growth_limit_kb and max_round_ms <= per_round_max_ms

    return {
        "stable": bool(stable),
        "rounds": rounds,
        "lie_records": lie_records,
        "clean_records": clean_records,
        "block_width": block_width,
        "bytes_per_round": bytes_per_round,
        "total_bytes_processed": bytes_per_round * rounds,
        "elapsed_ms": round(total_ms, 3),
        "avg_round_ms": avg_round_ms,
        "min_round_ms": round(min(per_round_ms), 3),
        "max_round_ms": max_round_ms,
        "throughput_mib_per_s": round((bytes_per_round * rounds) / max(total_ms / 1000.0, 1e-9) / (1024 * 1024), 3),
        "rss_peak_kb": rss_kb,
        "tracemalloc_peak_kb": round(peak_traced / 1024.0, 2),
        "wave_current_kb": wave_current_kb,
        "memory_growth_kb": memory_growth_kb,
        "memory_growth_limit_kb": memory_growth_limit_kb,
        "per_round_max_ms_limit": per_round_max_ms,
        "note": "裁决为单次线性扫描且在首个谎称块停步；经典解析全程定宽推进；无模块级输入缓存。",
    }
