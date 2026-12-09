"""刀3 · 双 END 空帧禁计有效吊次（主链路干跑探测）。

探测只分析不写账：给定字节流，切出双 END 空帧并预报两路径记账结果。
真正落账走 /api/hoist/empty-frame/ingest（甲零增 / 乙廊草稿）。
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from cobsquay.stuffing.empty_frame import analyze_stream

CUT_ID = 3
TITLE = "双END空帧"

SAMPLE_ID = "QY-END-EMPTY-03"
_FIXTURE = Path(__file__).resolve().parents[3] / "fixtures" / "empty_frame_samples.json"


def load_sample(sample_id: str = SAMPLE_ID) -> dict[str, Any] | None:
    try:
        with _FIXTURE.open("r", encoding="utf-8") as f:
            rows = json.load(f)
    except OSError:
        return None
    for row in rows:
        if row.get("id") == sample_id:
            return row
    return None


def handle(payload: dict | None = None) -> dict:
    payload = payload or {}
    frame_hex = (payload.get("frame_hex") or "").strip()
    sample = None
    if not frame_hex:
        sample = load_sample()
        if not sample:
            return {"status": "error", "cut_id": CUT_ID, "detail": "no_frame_and_sample_missing"}
        frame_hex = sample["stream_hex"]
    try:
        stream = bytes.fromhex(frame_hex.replace(" ", ""))
    except ValueError:
        return {"status": "error", "cut_id": CUT_ID, "title": TITLE, "detail": "bad_hex"}
    analysis = analyze_stream(stream)
    body: dict[str, Any] = {
        "status": "ok",
        "cut_id": CUT_ID,
        "title": TITLE,
        "writes_formal": False,
        "rule": "两枚END贴在一起是空吊，不是有效吊次",
        "sample_id": sample["id"] if sample else None,
        "stream_bytes": len(stream),
        "analysis": analysis,
        "forecast": {
            "path_a": "空帧丢弃，正式吊次册零增",
            "path_b": "空帧进拒帧廊草稿，裁定前有效吊次停住不加一，裁定后记无效不晋升",
            "valid_lift_increment": analysis["valid_frames"],
            "empty_frame_lift_increment": 0,
        },
    }
    return body
