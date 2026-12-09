"""拒帧廊：记录与展示不可升册帧。"""

from __future__ import annotations

from typing import Any

from cobsquay import db
from cobsquay.stuffing.slip import slip_decode


class RefuseService:
    def list_entries(self, limit: int = 100) -> list[dict[str, Any]]:
        with db.transaction() as conn:
            rows = conn.execute(
                """
                SELECT id, source, frame_hex, reason_code, reason_text, created_at,
                       berth_id, adjudication
                FROM refuse_frames ORDER BY id DESC LIMIT ?
                """,
                (limit,),
            ).fetchall()
        out = []
        for r in rows:
            item = dict(r)
            item["display_status"] = self._display_status(item["reason_code"])
            item["adjudication_label"] = self._adjudication_label(item["adjudication"])
            out.append(item)
        return out

    def _display_status(self, code: str) -> str:
        mapping = {
            "decode_fail": "拒收",
            "missing_end": "缺END",
            "esc_truncated": "ESC半截",
            "tail_garbage": "尾垃圾",
            "empty_frame": "空帧",
            "stream_not_single_frame": "整流非单帧",
        }
        return mapping.get(code, "拒收")

    @staticmethod
    def _adjudication_label(state: str) -> str:
        return {"draft": "草稿待裁定", "invalid": "已裁定无效", "final": "终态"}.get(
            state, state
        )

    def ingest_probe(self, frame_hex: str, source: str = "manual") -> dict[str, Any]:
        try:
            frame = bytes.fromhex(frame_hex.replace(" ", ""))
        except ValueError:
            return self._store(source, frame_hex, "bad_hex", "十六进制非法")
        _, slip_err = slip_decode(frame, require_boundaries=True)
        if slip_err:
            return self._store(source, frame_hex.replace(" ", ""), slip_err, f"SLIP 检失败: {slip_err}")
        return {"ok": True, "accepted": False, "reason": None}

    def _store(self, source: str, frame_hex: str, code: str, text: str) -> dict[str, Any]:
        with db.transaction() as conn:
            cur = conn.execute(
                """
                INSERT INTO refuse_frames (source, frame_hex, reason_code, reason_text)
                VALUES (?, ?, ?, ?)
                """,
                (source, frame_hex, code, text),
            )
            rid = cur.lastrowid
        return {"ok": True, "refuse_id": rid, "reason_code": code, "reason_text": text}

    def summary(self) -> dict[str, Any]:
        with db.transaction() as conn:
            total = conn.execute("SELECT COUNT(*) FROM refuse_frames").fetchone()[0]
            by_code = conn.execute(
                """
                SELECT reason_code, COUNT(*) AS c FROM refuse_frames
                GROUP BY reason_code ORDER BY c DESC
                """
            ).fetchall()
        return {"total": total, "by_code": [dict(r) for r in by_code]}