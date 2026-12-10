"""xorloom-11 验收测试：对齐填充谎称禁跳游标（LOOM-PAD-6 / COMB-LIE-8）。

覆盖工单全部硬要求：
* 填充识别面：标准流与“申报吞填充”变体都被判 padding_lie，干净流不误伤；
* 游标跳步面：填充净推进恒 0，游标停在跳步前位置 32，naive 跳步步过 [9,10,11]；
* 正式块长度面（甲路径）：投喂谎称源后正式切削册零增；
* 五页同源：投喂响应 / 迹预览 / 废块匣 / 正式册 / 温升板共用同一裁决坐标；
* 争用：并发双请求同一谎称源只落一套账（source_key 去重），无“正式块两段”；
* 第二目标：填充风暴下耗时有界、tracemalloc 波次内存不持续上涨。
"""

from __future__ import annotations

import json
import threading
from concurrent.futures import ThreadPoolExecutor

import pytest
from fastapi.testclient import TestClient

from xorloom.app import create_app
from xorloom.comb.parser import build_header_bytes, build_tooth_record, parse_comb_buffer
from xorloom.comb.cuts import cut_11_padding_lie as cut11
from xorloom.comb.padding_lie import (
    CANONICAL_BLOCK_ID,
    CANONICAL_PAD_LEN,
    CANONICAL_SHIFT_ID,
    adjudicate_padding_lie,
    build_loom_pad_6_stream,
)
from xorloom.heatperf.parse_storm import run_storm
from xorloom.loom import padding_case
from xorloom.comb.xor_lane import compute_lane_parity
import struct


@pytest.fixture(scope="module")
def client():
    return TestClient(create_app())


def _login(client: TestClient) -> str:
    r = client.post("/api/auth/login", json={"username": "loom01", "password": "loom01"})
    assert r.status_code == 200
    return r.json()["token"]


def _absorbed_pad_stream() -> bytes:
    """旧缺陷形态：真实载荷 10B + 6B PAD-06 对齐填充，decl=16（未超槽容量）。"""
    bw = 48
    lie = bytearray(bw)
    lie[0:4] = b"TOTH"
    struct.pack_into(">HHH", lie, 4, 8, 8, 16)  # cut_seq=8 tooth_no=8 decl=16
    lie[10:20] = b"COMB-LIE-8"
    lie[20:26] = b"PAD-06"
    lie[bw - 1] = compute_lane_parity(bytes(lie[: bw - 1]))
    stream = build_header_bytes(2, bw, 9011)
    stream += build_tooth_record(bw, 1, 1, b"BEFORE-A")
    stream += build_tooth_record(bw, 2, 2, b"BEFORE-B")
    stream += bytes(lie)
    stream += build_tooth_record(bw, 9, 9, b"AFTER-9")
    return stream


# ---------------------------------------------------------------------------
# 纯裁决层：坐标与不变量
# ---------------------------------------------------------------------------


def test_canonical_case_coordinates_match_ticket():
    buf = build_loom_pad_6_stream()
    v = adjudicate_padding_lie(buf)
    assert v.has_lie
    assert v.shift_id == CANONICAL_SHIFT_ID == "LOOM-PAD-6"
    assert v.block_id == CANONICAL_BLOCK_ID == "COMB-LIE-8"
    assert v.expected_pad_len_hint == CANONICAL_PAD_LEN == 6

    lie = v.primary_lie()
    assert lie is not None
    # 游标跳步前位置已知 = 32（COMB 头之后、谎称块槽起点）
    assert lie.cursor_before == 32
    assert lie.slot_offset == 32
    # 已知填充长度 6（PAD-06 标记段）
    assert lie.pad_len == 6
    marker_segments = [s for s in lie.segments if s.length == 6 and "PAD" in s.detail]
    assert marker_segments, lie.segments
    # 信任申报的 naive 游标会一步跨过中间三齿 9/10/11，落在 224
    assert lie.skipped_tooth_nos == [9, 10, 11]
    assert lie.skipped_offsets == [80, 128, 176]
    assert lie.naive_cursor_after == 224
    # 抗谎称游标：填充不带动任何净推进，并在跳步前位置停住
    assert lie.padding_net_advance == 0
    assert v.padding_net_advance == 0
    assert v.cursor_before == 32 and v.cursor_after == 32 and v.halted_at_lie
    assert v.to_dict()["formal_blocks_added"] == 0


def test_absorbed_padding_variant_also_flagged_and_parser_not_false_green():
    buf = _absorbed_pad_stream()
    v = adjudicate_padding_lie(buf)
    assert v.has_lie
    lie = v.primary_lie()
    assert lie.cursor_before == 128  # 32 + 2*48，跳步前位置
    assert lie.pad_len == 6
    assert "explicit_padding_marker_claimed" in lie.lie_signals

    # 经典解析器此前对该形态判 ok=True（假绿）；现在必须挂 padding_lie。
    parsed = parse_comb_buffer(buf)
    assert "padding_lie" in parsed.scrap_reasons
    assert parsed.ok is False


def test_clean_streams_remain_green():
    bw = 48
    stream = build_header_bytes(2, bw, 9011)
    stream += build_tooth_record(bw, 1, 1, b"G01")
    stream += build_tooth_record(bw, 2, 2, b"FEED-120")
    v = adjudicate_padding_lie(stream)
    assert not v.has_lie
    assert v.ok
    assert len(v.confirmed_teeth) == 2
    parsed = parse_comb_buffer(stream)
    assert parsed.ok and not parsed.scrap_reasons


def test_diagnose_hook_contract_and_rich_case():
    # 既有参数化测试使用的垃圾样例必须保持钩子契约。
    junk = cut11.diagnose_buffer(b"\x00\x01COMB")
    assert junk["cut_no"] == 11
    assert junk["pending_only"] is True
    assert "verdict" not in junk

    rich = cut11.diagnose_buffer(build_loom_pad_6_stream())
    assert rich["cut_no"] == 11
    assert rich["pending_only"] is True  # 诊断钩永不改母仓契约
    assert rich["padding_lie"] is True
    assert rich["shift_id"] == "LOOM-PAD-6"
    assert rich["block_id"] == "COMB-LIE-8"
    assert rich["pad_len"] == 6
    assert rich["cursor_before"] == 32
    assert rich["skipped_tooth_nos"] == [9, 10, 11]


# ---------------------------------------------------------------------------
# HTTP 五页同源
# ---------------------------------------------------------------------------


def test_feed_lie_chain_consistent_across_five_pages(client):
    token = _login(client)
    headers = {"X-Xorloom-Token": token}
    buf = build_loom_pad_6_stream()
    key = padding_case.source_key_for(buf)

    formal_before = client.get("/api/spindle/formal", headers=headers).json()

    r = client.post(
        "/api/loom/feed",
        headers=headers,
        json={"label": "LOOM-PAD-6 班次复现", "raw_hex": buf.hex(),
              "shift_id": "LOOM-PAD-6", "block_id": "COMB-LIE-8"},
    )
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["parse_ok"] is False
    assert "padding_lie" in body["scrap_reasons"]
    pc = body["padding_case"]
    assert pc["source_key"] == key
    assert pc["shift_id"] == "LOOM-PAD-6"
    assert pc["block_id"] == "COMB-LIE-8"
    assert pc["pad_len"] == 6
    assert pc["cursor_before"] == 32
    assert pc["padding_net_advance"] == 0
    assert pc["skipped_tooth_nos"] == [9, 10, 11]
    assert pc["resolution"] == "path_a_cursor_hold_formal_zero"
    feed_id = body["feed_id"]
    trace_id = body["trace"]["trace_id"]

    # 切削迹预览面：红 + 同源裁决坐标 + 填充段不进 teeth。
    traces = client.get("/api/spindle/traces", headers=headers).json()
    trace_row = next(t for t in traces if t["id"] == trace_id)
    assert trace_row["preview_ok"] is False
    summary = trace_row["summary"]
    assert summary["parse_ok"] is False
    assert summary["shift_id"] == "LOOM-PAD-6"
    assert summary["block_id"] == "COMB-LIE-8"
    assert summary["cursor"]["padding_net_advance"] == 0
    assert summary["cursor"]["cursor_after"] == 32
    assert summary["padding_lies"][0]["skipped_tooth_nos"] == [9, 10, 11]
    assert all(t.get("tooth_no") != 8 for t in summary["teeth"])  # 谎称块不画成切削
    lie_segment = [s for s in summary["segments"] if s["kind"] == "padding_lie"]
    assert lie_segment and lie_segment[0]["offset"] == 32

    # 废块匣面：该源必须有且仅有一条带完整坐标的 padding_lie 谎称条
    # （若本用例与 cut11 run 用例共享同一 canonical 源，去重复用同一 feed，
    # 按 feed_id 作用域断言以兼容随机测试顺序）。
    scrap = client.get("/api/scrap/box", headers=headers).json()
    new_lie_rows = [
        s for s in scrap
        if s["reason_code"] == "padding_lie" and s["feed_id"] == feed_id
    ]
    assert len(new_lie_rows) == 1, [(s["id"], s["feed_id"], s["reason_code"]) for s in scrap if s["reason_code"] == "padding_lie"]
    detail = json.loads(new_lie_rows[0]["detail"])
    assert detail["shift"] == "LOOM-PAD-6"
    assert detail["block"] == "COMB-LIE-8"
    assert detail["pad_len"] == 6
    assert detail["cursor_before"] == 32
    assert detail["skipped_tooth_nos"] == [9, 10, 11]

    # 正式切削册面（甲路径）：零增，且没有任何行关联该红迹。
    formal_after = client.get("/api/spindle/formal", headers=headers).json()
    assert len(formal_after) == len(formal_before)
    assert all(f.get("trace_id") != trace_id for f in formal_after)
    assert body["surfaces"]["formal"]["added"] == 0

    # 温升内存板页面可访问（风暴端点另测）。
    heat = client.get("/api/heat/board", headers=headers)
    assert heat.status_code == 200

    # 案例台账可查且同源。
    cases = client.get("/api/cuts/11/cases").json()["cases"]
    assert any(c["source_key"] == key and c["feed_id"] == feed_id for c in cases)


def test_cut11_run_keeps_pending_contract_and_adjudicates(client):
    buf = build_loom_pad_6_stream()
    r = client.post("/api/cuts/11/run", json={
        "note": "LOOM-PAD-6/COMB-LIE-8 并发源",
        "sample_hex": buf.hex(),
        "shift_id": "LOOM-PAD-6",
        "block_id": "COMB-LIE-8",
    })
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["status"] == "pending"  # 母仓契约不破坏
    assert body["cut_no"] == 11
    assert body["formal_mutated"] is False
    assert body["adjudicated"] is True and body["has_padding_lie"] is True
    assert body["padding_case"]["pad_len"] == 6


def test_cut11_inspect_is_readonly(client):
    buf = build_loom_pad_6_stream()
    before = padding_case.list_cases(limit=1000)
    r = client.post("/api/cuts/11/inspect", json={"sample_hex": buf.hex()})
    assert r.status_code == 200
    assert r.json()["has_padding_lie"] is True
    after = padding_case.list_cases(limit=1000)
    assert len(after) == len(before)  # inspect 不落账


# ---------------------------------------------------------------------------
# 争用：并发双请求同一谎称源
# ---------------------------------------------------------------------------


def test_concurrent_feed_service_same_source_single_ledger():
    # 用与五页测试不同的变体，保证 source_key 在本测试内全新。
    raw = build_loom_pad_6_stream(skip_teeth=(31, 32, 33))
    key = padding_case.source_key_for(raw)
    barrier = threading.Barrier(2)
    results: list[dict] = []
    errors: list[BaseException] = []

    def worker():
        try:
            barrier.wait(timeout=10)
            res = padding_case.run_padding_case(raw, label="CONCURRENT-SERVICE")
            results.append(res)
        except BaseException as exc:  # noqa: BLE001
            errors.append(exc)

    threads = [threading.Thread(target=worker) for _ in range(2)]
    for t in threads:
        t.start()
    for t in threads:
        t.join(timeout=30)
    assert not errors, errors
    assert len(results) == 2
    feed_ids = {r["feed_id"] for r in results}
    assert len(feed_ids) == 1  # 同一源只创建一个投喂/迹/账套
    dedup = sorted(r["deduplicated"] for r in results)
    assert dedup == [False, True]  # 一个创建、一个复用

    case = padding_case.fetch_case_by_key(key)
    assert case is not None and case["deduplicated"] in (0, 1)
    conn = __import__("xorloom.db", fromlist=["connect"]).connect()
    try:
        n = conn.execute(
            "SELECT COUNT(*) AS c FROM padding_lie_cases WHERE source_key=?", (key,)
        ).fetchone()["c"]
        lie_rows = conn.execute(
            "SELECT COUNT(*) AS c FROM scrap_blocks WHERE feed_id=? AND reason_code='padding_lie'",
            (case["feed_id"],),
        ).fetchone()["c"]
    finally:
        conn.close()
    assert n == 1
    assert lie_rows == 1  # 标准流只有一个谎称块 → 一条谎称条；无“正式块两段”


def test_concurrent_cut11_http_dual_requests(client):
    raw = build_loom_pad_6_stream(skip_teeth=(41, 42, 43))
    key = padding_case.source_key_for(raw)
    barrier = threading.Barrier(2)
    responses: list[tuple[int, dict]] = []
    errors: list[BaseException] = []

    def worker(loom_id: int):
        try:
            barrier.wait(timeout=10)
            r = client.post(
                "/api/cuts/11/run",
                json={
                    "note": "dual-loom contention",
                    "sample_hex": raw.hex(),
                    "shift_id": "LOOM-PAD-6",
                    "block_id": "COMB-LIE-8",
                    "loom_id": loom_id,
                    "buffer_token": "LOOM-PAD-6-CONTENTION-41",
                },
            )
            responses.append((r.status_code, r.json()))
        except BaseException as exc:  # noqa: BLE001
            errors.append(exc)

    with ThreadPoolExecutor(max_workers=2) as pool:
        futs = [pool.submit(worker, 1), pool.submit(worker, 2)]
        for f in futs:
            f.result(timeout=60)
    assert not errors, errors
    assert len(responses) == 2
    for status, body in responses:
        assert status == 200
        assert body["status"] == "pending"
        assert body["formal_mutated"] is False
        assert body["padding_case"]["source_key"] == key
    feed_ids = {body["padding_case"]["feed_id"] for _, body in responses}
    assert len(feed_ids) == 1  # 双请求同源 → 同一套五页账

    # 两台织机的争用留痕至少有一条 loom_contention，且账套仍唯一。
    contentions = [body["padding_case"]["contention"] for _, body in responses]
    assert any(c.get("loom_contention") for c in contentions), contentions

    from xorloom import db
    trace_id = body["padding_case"].get("trace_id")
    conn = db.connect()
    try:
        n = conn.execute("SELECT COUNT(*) AS c FROM padding_lie_cases WHERE source_key=?", (key,)).fetchone()["c"]
        # 甲路径：该争用源的红迹绝不进正式切削册（作用域断言，不影响同会话其它用例）。
        formal_for_trace = conn.execute(
            "SELECT COUNT(*) AS c FROM formal_cuts WHERE trace_id=?", (trace_id,)
        ).fetchone()["c"]
    finally:
        conn.close()
    assert n == 1
    assert formal_for_trace == 0


# ---------------------------------------------------------------------------
# 第二目标：填充风暴性能 + 内存稳定
# ---------------------------------------------------------------------------


def test_padding_storm_performance_and_memory_stable():
    report = run_storm(rounds=8, lie_records=500, clean_records=16)
    assert report["stable"], report
    assert report["max_round_ms"] < 500, report
    assert report["memory_growth_kb"] <= 4096, report
    assert report["total_bytes_processed"] > 0


def test_storm_endpoint_on_heat_board(client):
    token = _login(client)
    r = client.post(
        "/api/heat/parse-storm",
        headers={"X-Xorloom-Token": token},
        json={"rounds": 6, "lie_records": 300, "clean_records": 8, "persist": True},
    )
    assert r.status_code == 200, r.text
    rep = r.json()
    assert rep["stable"] is True
    assert rep["thermal_sample_id"] > 0

    board = client.get("/api/heat/board", headers={"X-Xorloom-Token": token}).json()
    assert any(row["id"] == rep["thermal_sample_id"] and row["loom_id"] == 11 for row in board)


def test_case_without_explicit_token_does_not_leak_buffer_leases():
    """填充风暴下不得为每个谎称源在进程内租约字典里留条目（内存不持续上涨）。"""
    from xorloom.loom.buffer_lock import registry

    raw = build_loom_pad_6_stream(skip_teeth=(71, 72, 73))
    res = padding_case.run_padding_case(raw, label="no-token lease leak check")
    assert res is not None and res["padding_case"]["contention"] == {"observed": False}
    tokens = [lease["token"] for lease in registry.snapshot()]
    assert not any(t.startswith("xorloom-11:") for t in tokens), tokens
