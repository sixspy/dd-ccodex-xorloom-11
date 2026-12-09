import importlib

import pytest


@pytest.mark.parametrize("no", range(1, 16))
def test_cut_diagnose_hooks(no: int):
    pkg = importlib.import_module(f"xorloom.comb.cuts.cut_{no:02d}_{_code(no)}")
    out = pkg.diagnose_buffer(b"\x00\x01COMB")
    assert out["cut_no"] == no
    assert out["pending_only"] is True


def _code(no: int) -> str:
    from xorloom.cut_registry import cut_meta

    meta = cut_meta(no)
    assert meta
    return str(meta["code"])