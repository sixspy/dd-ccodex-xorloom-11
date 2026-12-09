import pytest

from xorloom.comb.parser import build_header_bytes, build_tooth_record, parse_comb_buffer
from xorloom.comb.stream_validator import full_scan
from xorloom.comb.xor_lane import verify_record_parity


def test_header_xor_valid():
    hdr = build_header_bytes(2, 48, 9011)
    assert verify_record_parity(hdr)
    assert hdr[:4] == b"COMB"


def test_roundtrip_stream_ok():
    bw = 48
    stream = build_header_bytes(2, bw, 9011)
    stream += build_tooth_record(bw, 1, 10, b"AXIS-Z1.0")
    stream += build_tooth_record(bw, 2, 11, b"FEED-120")
    parsed = parse_comb_buffer(stream)
    assert parsed.ok
    assert len(parsed.teeth) == 2
    assert parsed.teeth[0].parity_ok


def test_trailing_garbage_flagged():
    bw = 48
    stream = build_header_bytes(2, bw, 9011)
    stream += build_tooth_record(bw, 1, 5, b"x")
    stream += b"\xde\xad\xbe\xef"
    parsed = parse_comb_buffer(stream)
    assert "trailing_garbage" in parsed.scrap_reasons


def test_full_scan_clean():
    bw = 48
    stream = build_header_bytes(2, bw, 9011)
    stream += build_tooth_record(bw, 1, 5, b"x")
    rep = full_scan(stream)
    assert rep.ok or len(rep.findings) == 0