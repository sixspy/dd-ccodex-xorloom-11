from xorloom.loom import ingest_rules
from xorloom.loom.buffer_lock import BufferRegistry


def test_ingest_rules_reject_bad_hex():
    res = ingest_rules.validate_hex_payload("0xZZ")
    assert not res.ok


def test_buffer_contention():
    reg = BufferRegistry()
    ok1, _ = reg.try_acquire("buf-a", 1, "甲机")
    ok2, reason = reg.try_acquire("buf-a", 2, "乙机")
    assert ok1 and not ok2 and reason == "loom_contention"