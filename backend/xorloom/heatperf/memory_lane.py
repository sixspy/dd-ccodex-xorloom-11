"""温升通道上的异或折皱采样算法。"""

from __future__ import annotations

from dataclasses import dataclass

from xorloom.comb.xor_lane import xor_fold_bytes


@dataclass(slots=True)
class MemoryLanePoint:
    offset: int
    value: int
    rolling_xor: int


def scan_lane(buf: bytes, window: int = 16) -> list[MemoryLanePoint]:
    if window < 1:
        window = 1
    points: list[MemoryLanePoint] = []
    rolling = 0
    for i in range(0, len(buf), window):
        chunk = buf[i : i + window]
        folding = xor_fold_bytes(chunk)
        rolling ^= folding
        points.append(MemoryLanePoint(offset=i, value=folding, rolling_xor=rolling))
    return points


def lane_spike_count(points: list[MemoryLanePoint], threshold: int = 0xE0) -> int:
    return sum(1 for p in points if p.value >= threshold)


def estimate_mem_kb_from_points(points: list[MemoryLanePoint], block_width: int) -> int:
    """粗估：用于演示板，非真实 OS 采样。"""
    if not points or block_width <= 0:
        return 0
    base = block_width * 4
    spikes = lane_spike_count(points)
    return base + spikes * 32