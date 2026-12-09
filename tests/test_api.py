import pytest
from fastapi.testclient import TestClient

from xorloom.app import create_app
from xorloom.comb.parser import build_header_bytes, build_tooth_record

@pytest.fixture(scope="module")
def client():
    return TestClient(create_app())


def _login(client) -> str:
    r = client.post("/api/auth/login", json={"username": "loom01", "password": "loom01"})
    assert r.status_code == 200
    return r.json()["token"]


def test_health(client):
    r = client.get("/health")
    assert r.status_code == 200
    assert r.json()["service"] == "xorloom"


def test_login_and_feed(client):
    token = _login(client)
    bw = 48
    stream = build_header_bytes(2, bw, 9011)
    stream += build_tooth_record(bw, 1, 3, b"G01")
    r = client.post(
        "/api/loom/feed",
        headers={"X-Xorloom-Token": token},
        json={"label": "pytest投喂", "raw_hex": stream.hex()},
    )
    assert r.status_code == 200
    body = r.json()
    assert body["parse_ok"] is True
    assert body["feed_id"] > 0


def test_traces_after_feed(client):
    token = _login(client)
    r = client.get("/api/spindle/traces", headers={"X-Xorloom-Token": token})
    assert r.status_code == 200
    assert len(r.json()) >= 1


def test_cut_pending(client):
    token = _login(client)
    r = client.post(
        "/api/cuts/03/run",
        headers={"X-Xorloom-Token": token},
        json={"note": "xor lane probe"},
    )
    assert r.status_code == 200
    assert r.json()["status"] == "pending"


def test_scrap_and_heat(client):
    token = _login(client)
    r1 = client.get("/api/scrap/box", headers={"X-Xorloom-Token": token})
    r2 = client.get("/api/heat/board", headers={"X-Xorloom-Token": token})
    assert r1.status_code == 200
    assert r2.status_code == 200