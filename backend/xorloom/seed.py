"""冷启动种子 — fixtures 与库内演示行。"""

from __future__ import annotations

import json
from pathlib import Path

from xorloom import db
from xorloom.auth import ensure_default_user
from xorloom.comb.parser import build_header_bytes, build_tooth_record, parse_comb_buffer

FIXTURE_DIR = Path(__file__).resolve().parents[2] / "fixtures"


def _sample_stream(block_width: int = 48) -> bytes:
    parts = [build_header_bytes(version=2, block_width=block_width, spindle_id=9011)]
    parts.append(build_tooth_record(block_width, cut_seq=1, tooth_no=3, payload=b"G01X12.5"))
    parts.append(build_tooth_record(block_width, cut_seq=2, tooth_no=4, payload=b"G02Y8.0"))
    return b"".join(parts)


def write_fixture_bin() -> Path:
    FIXTURE_DIR.mkdir(parents=True, exist_ok=True)
    path = FIXTURE_DIR / "comb_lane_seed.bin"
    path.write_bytes(_sample_stream())
    meta = {
        "description": "数控主轴黑匣定长梳状块样例",
        "block_width": 48,
        "spindle_id": 9011,
    }
    (FIXTURE_DIR / "comb_lane_seed.json").write_text(json.dumps(meta, ensure_ascii=False, indent=2), encoding="utf-8")
    return path


def bootstrap_database() -> dict:
    conn = db.connect()
    db.init_schema(conn)
    ensure_default_user(conn)
    existing = conn.execute("SELECT COUNT(*) AS c FROM comb_feeds").fetchone()["c"]
    if existing:
        conn.close()
        write_fixture_bin()
        return {"skipped": True, "feeds": existing}
    for ver, label in [(1, "黑匣v1"), (2, "黑匣v2"), (3, "黑匣v3")]:
        conn.execute(
            "INSERT OR IGNORE INTO blackbox_versions(version, label, registered) VALUES (?,?,1)",
            (ver, label),
        )
    stream = _sample_stream()
    hex_payload = stream.hex()
    feed = conn.execute(
        "INSERT INTO comb_feeds(label, raw_hex, byte_len) VALUES (?,?,?)",
        ("种子投喂", hex_payload, len(stream)),
    )
    feed_id = feed.lastrowid
    parsed = parse_comb_buffer(stream)
    summary = {
        "tooth_count": len(parsed.teeth),
        "spindle_id": parsed.header.spindle_id if parsed.header else 0,
        "scrap": parsed.scrap_reasons,
    }
    conn.execute(
        "INSERT INTO cut_traces(feed_id, tooth_count, spindle_id, summary_json, preview_ok) VALUES (?,?,?,?,?)",
        (feed_id, len(parsed.teeth), summary["spindle_id"], json.dumps(summary, ensure_ascii=False), 1 if parsed.ok else 0),
    )
    conn.execute(
        "INSERT INTO scrap_blocks(feed_id, reason_code, detail) VALUES (?,?,?)",
        (feed_id, "demo_box", "种子废块演示"),
    )
    conn.execute(
        "INSERT INTO thermal_samples(loom_id, mem_kb, threshold_kb, xor_digest_hex, kit_green) VALUES (?,?,?,?,?)",
        (1, 640, 1024, stream[-16:].hex(), 0),
    )
    conn.execute(
        "INSERT INTO loom_sessions(loom_name, buffer_token, active) VALUES (?,?,?)",
        ("织机甲", "buf-alpha", 1),
    )
    conn.commit()
    conn.close()
    write_fixture_bin()
    return {"feed_id": feed_id, "bytes": len(stream), "teeth": len(parsed.teeth)}