"""第二目标：空帧风暴压测 —— 零崩溃，内存尖峰不得越线。

只绿功能不算完成：这里压的是主链路在风暴下的存活与内存。
"""

import os

import pytest
from fastapi.testclient import TestClient

from cobsquay import db
from cobsquay.app import create_app
from cobsquay.hoist.empty_frame_service import EmptyFrameService

BERTH_C3 = 4
BERTH_B1 = 3

STORM_EMPTIES = 100_000      # 甲路径风暴：10 万枚双END空帧
PATH_B_EMPTIES = 3_000       # 乙路径风暴：廊草稿逐条落账
RSS_BUDGET_MB = 64           # 内存尖峰红线


def _rss_mb() -> float:
    with open("/proc/self/status", "r", encoding="utf-8") as f:
        for line in f:
            if line.startswith("VmRSS"):
                return int(line.split()[1]) / 1024.0
    raise RuntimeError("VmRSS unavailable")


@pytest.fixture()
def client():
    return TestClient(create_app())


@pytest.fixture()
def headers(client):
    res = client.post("/api/auth/login", json={"username": "quay01", "password": "quay01"})
    return {"Authorization": "Bearer " + res.json()["token"]}


def test_empty_storm_path_a_zero_crash_memory_within_line(client, headers):
    client.post("/api/hoist/empty-frame/policy", headers=headers,
                json={"berth_id": BERTH_C3, "path": "A"})
    stream_hex = "c0" * (STORM_EMPTIES + 1)  # N+1 枚 END 夹出 N 枚空帧
    rss_before = _rss_mb()
    res = client.post("/api/hoist/empty-frame/ingest", headers=headers, json={
        "berth_id": BERTH_C3, "hoist_label": "STORM-C3", "stream_hex": stream_hex,
    })
    assert res.status_code == 200  # 零崩溃
    body = res.json()
    assert body["ok"] is True
    assert body["empty_frames"] == STORM_EMPTIES
    assert body["valid_frames"] == 0
    assert body["formal_after"] - body["formal_before"] == 0  # 册面零增
    rss_after = _rss_mb()
    spike = rss_after - rss_before
    assert spike < RSS_BUDGET_MB, f"内存尖峰越线: +{spike:.1f}MB > {RSS_BUDGET_MB}MB"
    st = client.get(f"/api/hoist/empty-frame/status?berth_id={BERTH_C3}",
                    headers=headers).json()
    assert st["surfaces"]["empty_count"]["total"] == STORM_EMPTIES
    assert st["consistent"] is True
    # 服务仍活着
    assert client.get("/api/meta/health").json()["status"] == "ok"


def test_empty_storm_path_b_gallery_exact(client, headers):
    client.post("/api/hoist/empty-frame/policy", headers=headers,
                json={"berth_id": BERTH_B1, "path": "B"})
    stream_hex = "c0" * (PATH_B_EMPTIES + 1)
    rss_before = _rss_mb()
    res = client.post("/api/hoist/empty-frame/ingest", headers=headers, json={
        "berth_id": BERTH_B1, "hoist_label": "STORM-B1", "stream_hex": stream_hex,
    })
    assert res.status_code == 200
    body = res.json()
    assert body["ok"] is True and body["empty_frames"] == PATH_B_EMPTIES
    spike = _rss_mb() - rss_before
    assert spike < RSS_BUDGET_MB, f"内存尖峰越线: +{spike:.1f}MB"
    st = client.get(f"/api/hoist/empty-frame/status?berth_id={BERTH_B1}",
                    headers=headers).json()
    assert st["surfaces"]["empty_count"]["draft"] == PATH_B_EMPTIES
    assert st["surfaces"]["gallery"]["draft"] == PATH_B_EMPTIES  # 廊面一条不漏
    assert st["surfaces"]["ledger"]["formal_total"] == 0
    assert st["consistent"] is True


def test_malformed_storm_no_crash(client, headers):
    """畸形字节风暴：全部拒帧，服务不得崩。"""
    client.post("/api/hoist/empty-frame/policy", headers=headers,
                json={"berth_id": BERTH_C3, "path": "A"})
    rng = os.urandom(64_000)
    res = client.post("/api/hoist/empty-frame/ingest", headers=headers, json={
        "berth_id": BERTH_C3, "hoist_label": "STORM-BAD", "stream_hex": rng.hex(),
    })
    assert res.status_code == 200
    body = res.json()
    assert body["ok"] is True
    assert body["formal_after"] - body["formal_before"] == body["valid_frames"]
    assert client.get("/api/meta/health").json()["status"] == "ok"


def test_storm_repeat_same_stream_idempotent(client, headers):
    """同一风暴流重复投喂：去重不双计。"""
    svc = EmptyFrameService()
    svc.set_policy(berth_id=BERTH_C3, path="A", actor="test")
    stream_hex = "c0" * 5001
    r1 = svc.ingest_stream(berth_id=BERTH_C3, hoist_label="S", stream_hex=stream_hex, actor="t")
    r2 = svc.ingest_stream(berth_id=BERTH_C3, hoist_label="S", stream_hex=stream_hex, actor="t")
    assert r1["ok"] and not r1["duplicate"]
    assert r2["ok"] and r2["duplicate"]
    st = svc.status(BERTH_C3)
    assert st["surfaces"]["empty_count"]["total"] == 5000
    with db.transaction() as conn:
        formal = conn.execute(
            "SELECT COUNT(*) FROM formal_hoist_entries WHERE berth_id = ?", (BERTH_C3,)
        ).fetchone()[0]
    assert formal == 0
