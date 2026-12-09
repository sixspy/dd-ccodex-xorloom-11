"""黑匣版本登记闸。"""

from __future__ import annotations

from xorloom import db
from xorloom.comb.constants import REGISTERED_BLACKBOX_VERSIONS


def registered_versions() -> list[dict]:
    conn = db.connect()
    try:
        rows = conn.execute(
            "SELECT version, label, registered FROM blackbox_versions ORDER BY version"
        ).fetchall()
        return [dict(r) for r in rows]
    finally:
        conn.close()


def is_version_allowed(version: int) -> bool:
    if version not in REGISTERED_BLACKBOX_VERSIONS:
        return False
    conn = db.connect()
    try:
        row = conn.execute(
            "SELECT registered FROM blackbox_versions WHERE version=?", (version,)
        ).fetchone()
        if row is None:
            return True
        return bool(row["registered"])
    finally:
        conn.close()


def gate_header_version(version: int) -> tuple[bool, str]:
    if version < 0:
        return False, "negative_version"
    if not is_version_allowed(version):
        return False, "version_unregistered"
    return True, "ok"