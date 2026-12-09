"""刀3 主链路：双END空帧禁计有效吊次。

失败现象对照：
- 甲盯计数：空帧仍被算成有效吊次 → test_path_a_*
- 乙盯廊面：廊面没留空帧、册上却多一格 → test_path_b_*
- 争用：两路同时丢空帧、两边都计入 → test_contention_*
- 假绿：空帧计数面/有效吊次册面/廊面三面须同源一致 → status 断言
"""

from concurrent.futures import ThreadPoolExecutor

import pytest
from fastapi.testclient import TestClient

from cobsquay import db
from cobsquay.app import create_app
from cobsquay.cut_registry import run_cut
from cobsquay.hoist.empty_frame_service import EmptyFrameService
from cobsquay.stuffing.cut_03_double_end_empty import load_sample

BERTH_C3 = 4  # 丙三泊位 · 集装箱深槽
BERTH_B1 = 3


@pytest.fixture()
def client():
    return TestClient(create_app())


@pytest.fixture()
def headers(client):
    res = client.post("/api/auth/login", json={"username": "quay01", "password": "quay01"})
    return {"Authorization": "Bearer " + res.json()["token"]}


def _formal_count(berth_id):
    with db.transaction() as conn:
        return conn.execute(
            "SELECT COUNT(*) FROM formal_hoist_entries WHERE berth_id = ?", (berth_id,)
        ).fetchone()[0]


def _gallery_empty_count(berth_id):
    with db.transaction() as conn:
        return conn.execute(
            "SELECT COUNT(*) FROM refuse_frames WHERE berth_id = ? AND reason_code = 'empty_frame'",
            (berth_id,),
        ).fetchone()[0]


# ---------- 样本与探测 ----------

def test_sample_fixture_shape():
    sample = load_sample()
    assert sample["id"] == "QY-END-EMPTY-03"
    assert sample["berth_id"] == BERTH_C3
    assert sample["expected"] == {
        "valid_frames": 2,
        "empty_frames": 1,
        "bad_frames": 0,
        "empty_lift_increment": 0,
    }


def test_cut03_probe_dry_run_no_writes():
    sample = load_sample()
    before = _formal_count(BERTH_C3)
    res = run_cut(3, {"frame_hex": sample["stream_hex"]})
    assert res["status"] == "ok"
    assert res["writes_formal"] is False
    assert res["analysis"]["empty_frames"] == 1
    assert res["analysis"]["valid_frames"] == 2
    assert res["forecast"]["empty_frame_lift_increment"] == 0
    # 干跑不写任何账
    assert _formal_count(BERTH_C3) == before
    assert _gallery_empty_count(BERTH_C3) == 0


def test_cut03_probe_default_sample_and_api(client, headers):
    res = run_cut(3, None)
    assert res["status"] == "ok"
    assert res["sample_id"] == "QY-END-EMPTY-03"
    api = client.post("/api/cuts/3/probe", headers=headers, json={})
    assert api.status_code == 200
    assert api.json()["analysis"]["empty_frames"] == 1


# ---------- 甲路径：空帧丢弃，正式册零增 ----------

def test_path_a_pure_double_end_zero_increment(client, headers):
    r = client.post("/api/hoist/empty-frame/policy", headers=headers,
                    json={"berth_id": BERTH_C3, "path": "A"})
    assert r.json()["ok"] is True
    before = _formal_count(BERTH_C3)
    ing = client.post("/api/hoist/empty-frame/ingest", headers=headers, json={
        "berth_id": BERTH_C3, "hoist_label": "HOIST-C3-DEEP", "stream_hex": "c0c0",
    })
    body = ing.json()
    assert body["ok"] is True
    assert body["empty_frames"] == 1
    assert body["valid_frames"] == 0
    assert body["formal_after"] - body["formal_before"] == 0  # 正式吊次册必须零增
    assert _formal_count(BERTH_C3) == before
    st = client.get(f"/api/hoist/empty-frame/status?berth_id={BERTH_C3}", headers=headers).json()
    assert st["policy"] == "A"
    assert st["surfaces"]["empty_count"]["total"] == 1
    assert st["surfaces"]["empty_count"]["dropped"] == 1
    assert st["surfaces"]["gallery"]["empty_total"] == 0  # 甲路径不留廊面账
    assert st["consistent"] is True


def test_path_a_sample_qy_end_empty_03(client, headers):
    sample = load_sample()
    client.post("/api/hoist/empty-frame/policy", headers=headers,
                json={"berth_id": BERTH_C3, "path": "A"})
    ing = client.post("/api/hoist/empty-frame/ingest", headers=headers, json={
        "berth_id": BERTH_C3,
        "hoist_label": sample["hoist_label"],
        "stream_hex": sample["stream_hex"],
    }).json()
    assert ing["ok"] is True
    assert ing["valid_frames"] == 2
    assert ing["empty_frames"] == 1
    # 有效吊次只 +2（两帧真载荷），空帧零增
    assert ing["formal_after"] - ing["formal_before"] == 2
    listed = client.get(f"/api/hoist/formal?berth_id={BERTH_C3}", headers=headers).json()
    assert len(listed["items"]) == 2
    assert _gallery_empty_count(BERTH_C3) == 0
    st = client.get(f"/api/hoist/empty-frame/status?berth_id={BERTH_C3}", headers=headers).json()
    assert st["consistent"] is True
    assert st["surfaces"]["ledger"]["stream_formal_actual"] == 2


# ---------- 乙路径：廊草稿 → 裁定无效，册面始终零增 ----------

def test_path_b_draft_then_adjudicate_invalid(client, headers):
    client.post("/api/hoist/empty-frame/policy", headers=headers,
                json={"berth_id": BERTH_C3, "path": "B"})
    before = _formal_count(BERTH_C3)
    ing = client.post("/api/hoist/empty-frame/ingest", headers=headers, json={
        "berth_id": BERTH_C3, "hoist_label": "HOIST-C3-DEEP", "stream_hex": "c0c0",
    }).json()
    assert ing["ok"] is True
    assert ing["empty_accounting"] == "gallery_draft"
    # 裁定前：有效吊次停住不加一
    assert _formal_count(BERTH_C3) == before
    assert _gallery_empty_count(BERTH_C3) == 1
    events = client.get(f"/api/hoist/empty-frame/events?berth_id={BERTH_C3}",
                        headers=headers).json()["items"]
    assert len(events) == 1 and events[0]["status"] == "draft"
    # 裁定：一次记成无效
    adj = client.post("/api/hoist/empty-frame/adjudicate", headers=headers,
                      json={"event_id": events[0]["id"]}).json()
    assert adj["ok"] is True and adj["status"] == "invalid"
    # 裁定后：册面仍零增，不得晋升
    assert _formal_count(BERTH_C3) == before
    # 重复裁定不得记第二次
    again = client.post("/api/hoist/empty-frame/adjudicate", headers=headers,
                        json={"event_id": events[0]["id"]}).json()
    assert again["ok"] is False and again["error"] == "already_adjudicated"
    st = client.get(f"/api/hoist/empty-frame/status?berth_id={BERTH_C3}", headers=headers).json()
    assert st["surfaces"]["gallery"]["invalid"] == 1
    assert st["consistent"] is True


def test_path_b_empty_never_promoted_via_legacy_commit(client, headers):
    sample = load_sample()
    client.post("/api/hoist/empty-frame/policy", headers=headers,
                json={"berth_id": BERTH_C3, "path": "B"})
    ing = client.post("/api/hoist/empty-frame/ingest", headers=headers, json={
        "berth_id": BERTH_C3, "hoist_label": sample["hoist_label"],
        "stream_hex": sample["stream_hex"],
    }).json()
    feed_id = ing["feed_id"]
    before = _formal_count(BERTH_C3)  # 主链路已记两帧真载荷
    # 旧升册口对整流投喂：拒，不得把空帧混进正式册
    legacy = client.post("/api/hoist/formal", headers=headers,
                         json={"feed_id": feed_id, "frame_version_id": 1}).json()
    assert legacy["ok"] is False
    assert legacy["error"] == "stream_not_single_frame"
    assert _formal_count(BERTH_C3) == before


def test_legacy_commit_pure_double_end_feed_refused(client, headers):
    client.post("/api/hoist/empty-frame/policy", headers=headers,
                json={"berth_id": BERTH_C3, "path": "A"})
    ing = client.post("/api/hoist/empty-frame/ingest", headers=headers, json={
        "berth_id": BERTH_C3, "hoist_label": "HOIST-C3-DEEP", "stream_hex": "c0c0",
    }).json()
    before = _formal_count(BERTH_C3)
    legacy = client.post("/api/hoist/formal", headers=headers,
                         json={"feed_id": ing["feed_id"], "frame_version_id": 1}).json()
    assert legacy["ok"] is False and legacy["error"] == "empty_frame"
    assert _formal_count(BERTH_C3) == before
    # 空帧账只留一种：旧口不得另记廊面
    assert _gallery_empty_count(BERTH_C3) == 0


# ---------- 当班选定后不许改口 ----------

def test_policy_locked_after_choice(client, headers):
    r1 = client.post("/api/hoist/empty-frame/policy", headers=headers,
                     json={"berth_id": BERTH_C3, "path": "A"}).json()
    assert r1["ok"] is True
    r2 = client.post("/api/hoist/empty-frame/policy", headers=headers,
                     json={"berth_id": BERTH_C3, "path": "B"}).json()
    assert r2["ok"] is False and r2["error"] == "policy_locked"
    same = client.post("/api/hoist/empty-frame/policy", headers=headers,
                       json={"berth_id": BERTH_C3, "path": "A"}).json()
    assert same["ok"] is True
    ing = client.post("/api/hoist/empty-frame/ingest", headers=headers, json={
        "berth_id": BERTH_C3, "hoist_label": "H", "stream_hex": "c0c0", "path": "B",
    }).json()
    assert ing["ok"] is False and ing["error"] == "policy_locked"


def test_paths_not_mixed_between_berths(client, headers):
    # 甲泊位：空帧只丢弃
    client.post("/api/hoist/empty-frame/policy", headers=headers,
                json={"berth_id": BERTH_C3, "path": "A"})
    client.post("/api/hoist/empty-frame/ingest", headers=headers, json={
        "berth_id": BERTH_C3, "hoist_label": "H", "stream_hex": "c0c0c0c0",
    })
    # 乙泊位：空帧只进廊草稿
    client.post("/api/hoist/empty-frame/policy", headers=headers,
                json={"berth_id": BERTH_B1, "path": "B"})
    client.post("/api/hoist/empty-frame/ingest", headers=headers, json={
        "berth_id": BERTH_B1, "hoist_label": "H", "stream_hex": "c0c0c0c0",
    })
    sta = client.get(f"/api/hoist/empty-frame/status?berth_id={BERTH_C3}", headers=headers).json()
    stb = client.get(f"/api/hoist/empty-frame/status?berth_id={BERTH_B1}", headers=headers).json()
    assert sta["surfaces"]["empty_count"]["dropped"] == 3
    assert sta["surfaces"]["gallery"]["empty_total"] == 0
    assert stb["surfaces"]["empty_count"]["draft"] == 3
    assert stb["surfaces"]["gallery"]["draft"] == 3
    assert sta["consistent"] and stb["consistent"]


# ---------- 争用：同流并发不得双计，空帧不得变有效吊次 ----------

def test_contention_same_stream_counted_once(client, headers):
    svc = EmptyFrameService()
    svc.set_policy(berth_id=BERTH_C3, path="A", actor="test")
    sample = load_sample()
    before = _formal_count(BERTH_C3)

    def ingest(_):
        return svc.ingest_stream(
            berth_id=BERTH_C3, hoist_label="HOIST-C3-DEEP",
            stream_hex=sample["stream_hex"], actor="race",
        )

    with ThreadPoolExecutor(max_workers=8) as pool:
        results = list(pool.map(ingest, range(8)))
    assert all(r["ok"] for r in results)
    assert sum(1 for r in results if not r.get("duplicate")) == 1
    assert sum(1 for r in results if r.get("duplicate")) == 7
    # 空帧只记一次，有效吊次只 +2
    st = svc.status(BERTH_C3)
    assert st["surfaces"]["empty_count"]["total"] == 1
    assert _formal_count(BERTH_C3) == before + 2
    assert st["consistent"] is True


def test_contention_distinct_streams_exact_counts(client, headers):
    svc = EmptyFrameService()
    svc.set_policy(berth_id=BERTH_C3, path="A", actor="test")
    streams = [("c0" * (n + 1)) for n in (1, 2, 3, 4, 5, 6)]  # 各含 n 枚空帧
    before = _formal_count(BERTH_C3)

    def ingest(hexs):
        return svc.ingest_stream(berth_id=BERTH_C3, hoist_label="H",
                                 stream_hex=hexs, actor="race")

    with ThreadPoolExecutor(max_workers=6) as pool:
        results = list(pool.map(ingest, streams))
    assert all(r["ok"] and not r.get("duplicate") for r in results)
    st = svc.status(BERTH_C3)
    assert st["surfaces"]["empty_count"]["total"] == sum((1, 2, 3, 4, 5, 6))
    assert _formal_count(BERTH_C3) == before  # 纯空帧风暴，册面零增
    assert st["consistent"] is True


# ---------- 坏帧与裸字节 ----------

def test_bad_frame_and_tail_bytes_refused(client, headers):
    client.post("/api/hoist/empty-frame/policy", headers=headers,
                json={"berth_id": BERTH_C3, "path": "A"})
    # c0 + 坏COBS(ff 缺零界) + c0，再拖一段裸字节
    ing = client.post("/api/hoist/empty-frame/ingest", headers=headers, json={
        "berth_id": BERTH_C3, "hoist_label": "H", "stream_hex": "c0ffc0ffee",
    }).json()
    assert ing["ok"] is True
    assert ing["bad_frames"] == 2  # 坏帧 + 尾裸字节
    assert ing["formal_after"] - ing["formal_before"] == 0
    refuse = client.get("/api/refuse/list", headers=headers).json()
    codes = [r["reason_code"] for r in refuse["items"]]
    assert "decode_fail" in codes and "missing_trailing_end" in codes
