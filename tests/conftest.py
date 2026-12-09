import os
import tempfile
from pathlib import Path

import pytest

_DB = tempfile.NamedTemporaryFile(suffix=".sqlite", delete=False)
_DB.close()
os.environ["XORLOOM_DB"] = _DB.name


@pytest.fixture(scope="session", autouse=True)
def _seed_session_db():
    from xorloom import db
    from xorloom.auth import ensure_default_user
    from xorloom.seed import bootstrap_database

    db.init_schema()
    bootstrap_database()
    conn = db.connect()
    ensure_default_user(conn)
    conn.close()
    yield
    try:
        Path(_DB.name).unlink(missing_ok=True)
    except OSError:
        pass