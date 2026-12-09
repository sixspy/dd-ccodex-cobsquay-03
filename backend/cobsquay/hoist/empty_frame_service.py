"""刀3 主链路：双 END 空帧禁计有效吊次。

当班路径（选定后不许改口，空帧记账只留一种，两边不得混用）：
- 甲路径 A：空帧直接丢弃，正式吊次册零增，不进拒帧廊。
- 乙路径 B：空帧进拒帧廊草稿；有效吊次计数裁定前停住不加一，
  裁定后一次记成无效，且不得晋升为正式吊次。

三面同源：空帧计数面（empty_frame_events）、有效吊次册面
（formal_hoist_entries / stream_ingests）、廊面（refuse_frames），
status() 在同一事务里读三面并给出一致性裁定。
"""

from __future__ import annotations

import hashlib
import sqlite3
from typing import Any

from cobsquay import db
from cobsquay.berth.service import BerthService
from cobsquay.stuffing.empty_frame import (
    EMPTY_FRAME_HEX,
    SEG_EMPTY,
    SEG_FRAME,
    SEG_HEAD,
    SEG_TAIL,
    decode_frame_chunk,
    iter_segments,
)
from cobsquay.stuffing.slip import hex_preview

PATH_A = "A"
PATH_B = "B"
_BATCH = 1000


class EmptyFrameService:
    # ---- 当班路径：选定后不许改口 ----
    def set_policy(self, *, berth_id: int, path: str, actor: str) -> dict[str, Any]:
        chosen = (path or "").strip().upper()
        if chosen not in (PATH_A, PATH_B):
            return {"ok": False, "error": "bad_path"}
        berth = BerthService().get(berth_id)
        if not berth:
            return {"ok": False, "error": "unknown_berth"}
        with db.transaction() as conn:
            row = conn.execute(
                "SELECT path FROM shift_policies WHERE berth_id = ?", (berth_id,)
            ).fetchone()
            if row is not None:
                if row["path"] != chosen:
                    return {
                        "ok": False,
                        "error": "policy_locked",
                        "locked_path": row["path"],
                        "detail": "当班选定后不许改口",
                    }
                return {"ok": True, "berth_id": berth_id, "path": chosen, "already": True}
            conn.execute(
                "INSERT INTO shift_policies (berth_id, path, set_by) VALUES (?, ?, ?)",
                (berth_id, chosen, actor),
            )
            BerthService(conn).audit(
                "policy_set", f"泊位{berth['code']} 选定{chosen}路径：双END空帧记账", actor
            )
        return {"ok": True, "berth_id": berth_id, "path": chosen, "already": False}

    def get_policy(self, berth_id: int) -> dict[str, Any]:
        with db.transaction() as conn:
            row = conn.execute(
                "SELECT path, set_by, set_at FROM shift_policies WHERE berth_id = ?",
                (berth_id,),
            ).fetchone()
        if not row:
            return {"berth_id": berth_id, "path": None}
        return {"berth_id": berth_id, **dict(row)}

    # ---- 主链路：流投喂 ----
    def ingest_stream(
        self,
        *,
        berth_id: int,
        hoist_label: str,
        stream_hex: str,
        path: str | None = None,
        actor: str,
    ) -> dict[str, Any]:
        try:
            stream = bytes.fromhex(stream_hex.replace(" ", ""))
        except ValueError:
            return {"ok": False, "error": "bad_hex"}
        if not stream:
            return {"ok": False, "error": "empty_stream"}
        berth = BerthService().get(berth_id)
        if not berth:
            return {"ok": False, "error": "unknown_berth"}
        digest = hashlib.sha256(stream).hexdigest()
        try:
            with db.transaction() as conn:
                resolved = self._resolve_policy(conn, berth_id, path, actor)
                if isinstance(resolved, dict):
                    return resolved
                policy = resolved
                dup = conn.execute(
                    "SELECT * FROM stream_ingests WHERE berth_id = ? AND stream_sha256 = ?",
                    (berth_id, digest),
                ).fetchone()
                if dup:
                    out = self._ingest_summary(dict(dup))
                    out.update({"ok": True, "duplicate": True, "path": policy})
                    return out
                cur = conn.execute(
                    """
                    INSERT INTO telemetry_feeds
                    (berth_id, hoist_label, raw_hex, payload_preview, stuffed_hex, created_by)
                    VALUES (?, ?, ?, ?, ?, ?)
                    """,
                    (
                        berth_id,
                        hoist_label,
                        stream.hex(),
                        hex_preview(stream, 32),
                        stream.hex(),
                        actor,
                    ),
                )
                feed_id = cur.lastrowid
                formal_before = self._formal_count(conn, berth_id)
                seq_row = conn.execute(
                    "SELECT COALESCE(MAX(sequence_no), 0) AS m FROM formal_hoist_entries WHERE berth_id = ?",
                    (berth_id,),
                ).fetchone()
                next_seq = int(seq_row["m"]) + 1
                valid = empty = bad = 0
                event_batch: list[tuple] = []
                for idx, (kind, chunk) in enumerate(iter_segments(stream)):
                    if kind == SEG_EMPTY:
                        empty += 1
                        if policy == PATH_A:
                            event_batch.append(
                                (berth_id, feed_id, idx, EMPTY_FRAME_HEX, PATH_A, "dropped", None)
                            )
                        else:
                            rid = self._refuse_insert(
                                conn, berth_id, f"stream:{feed_id}#{idx}",
                                EMPTY_FRAME_HEX, "empty_frame",
                                "双END空帧：裁定前有效吊次停住不加一", "draft",
                            )
                            event_batch.append(
                                (berth_id, feed_id, idx, EMPTY_FRAME_HEX, PATH_B, "draft", rid)
                            )
                        if len(event_batch) >= _BATCH:
                            self._event_flush(conn, event_batch)
                        continue
                    if kind == SEG_FRAME:
                        payload, err = decode_frame_chunk(chunk)
                        if err is None:
                            conn.execute(
                                """
                                INSERT INTO formal_hoist_entries
                                (feed_id, berth_id, hoist_label, sequence_no, payload_hex,
                                 frame_version_id)
                                VALUES (?, ?, ?, ?, ?, NULL)
                                """,
                                (feed_id, berth_id, hoist_label, next_seq, payload.hex()),
                            )
                            next_seq += 1
                            valid += 1
                        else:
                            bad += 1
                            self._refuse_insert(
                                conn, berth_id, f"stream:{feed_id}#{idx}",
                                chunk.hex(), "decode_fail", f"主链路解帧失败: {err}", "final",
                            )
                        continue
                    # head / tail 裸字节不成帧
                    bad += 1
                    reason = "missing_leading_end" if kind == SEG_HEAD else "missing_trailing_end"
                    self._refuse_insert(
                        conn, berth_id, f"stream:{feed_id}#{idx}",
                        chunk.hex(), reason, "帧界外裸字节禁并入正式册", "final",
                    )
                if event_batch:
                    self._event_flush(conn, event_batch)
                formal_after = self._formal_count(conn, berth_id)
                conn.execute(
                    """
                    INSERT INTO stream_ingests
                    (berth_id, feed_id, hoist_label, path, stream_sha256,
                     valid_frames, empty_frames, bad_frames, formal_before, formal_after,
                     created_by)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (berth_id, feed_id, hoist_label, policy, digest,
                     valid, empty, bad, formal_before, formal_after, actor),
                )
                ingest_id = conn.execute(
                    "SELECT id FROM stream_ingests WHERE berth_id = ? AND stream_sha256 = ?",
                    (berth_id, digest),
                ).fetchone()["id"]
                BerthService(conn).audit(
                    "stream_ingest",
                    f"泊位{berth['code']} 流投喂 feed={feed_id} 路径{policy} "
                    f"有效+{valid} 空帧{empty} 坏帧{bad} 册{formal_before}→{formal_after}",
                    actor,
                )
        except sqlite3.IntegrityError:
            # 争用：并发同流只有一路落账，另一路按重复流回读，绝不重复计
            dup = self._find_ingest(berth_id, digest)
            if dup:
                out = self._ingest_summary(dup)
                out.update({"ok": True, "duplicate": True})
                return out
            raise
        return {
            "ok": True,
            "duplicate": False,
            "ingest_id": ingest_id,
            "feed_id": feed_id,
            "berth": berth,
            "path": policy,
            "valid_frames": valid,
            "empty_frames": empty,
            "bad_frames": bad,
            "formal_before": formal_before,
            "formal_after": formal_after,
            "empty_accounting": (
                "dropped_zero_increment" if policy == PATH_A else "gallery_draft"
            ),
        }

    def _resolve_policy(self, conn, berth_id: int, path: str | None, actor: str):
        row = conn.execute(
            "SELECT path FROM shift_policies WHERE berth_id = ?", (berth_id,)
        ).fetchone()
        asked = (path or "").strip().upper() or None
        if asked is not None and asked not in (PATH_A, PATH_B):
            return {"ok": False, "error": "bad_path"}
        if row is None:
            chosen = asked or PATH_A
            conn.execute(
                "INSERT OR IGNORE INTO shift_policies (berth_id, path, set_by) VALUES (?, ?, ?)",
                (berth_id, chosen, actor),
            )
            again = conn.execute(
                "SELECT path FROM shift_policies WHERE berth_id = ?", (berth_id,)
            ).fetchone()
            return again["path"]
        if asked is not None and asked != row["path"]:
            return {
                "ok": False,
                "error": "policy_locked",
                "locked_path": row["path"],
                "detail": "当班选定后不许改口",
            }
        return row["path"]

    @staticmethod
    def _formal_count(conn, berth_id: int) -> int:
        row = conn.execute(
            "SELECT COUNT(*) AS c FROM formal_hoist_entries WHERE berth_id = ?", (berth_id,)
        ).fetchone()
        return int(row["c"])

    @staticmethod
    def _refuse_insert(conn, berth_id, source, frame_hex, code, text, adjudication) -> int:
        cur = conn.execute(
            """
            INSERT INTO refuse_frames
            (source, frame_hex, reason_code, reason_text, berth_id, adjudication)
            VALUES (?, ?, ?, ?, ?, ?)
            """,
            (source, frame_hex, code, text, berth_id, adjudication),
        )
        return int(cur.lastrowid)

    @staticmethod
    def _event_flush(conn, batch: list[tuple]) -> None:
        conn.executemany(
            """
            INSERT INTO empty_frame_events
            (berth_id, feed_id, frame_index, frame_hex, path, status, refuse_id)
            VALUES (?, ?, ?, ?, ?, ?, ?)
            """,
            batch,
        )
        batch.clear()

    def _find_ingest(self, berth_id: int, digest: str) -> dict | None:
        with db.transaction() as conn:
            row = conn.execute(
                "SELECT * FROM stream_ingests WHERE berth_id = ? AND stream_sha256 = ?",
                (berth_id, digest),
            ).fetchone()
        return dict(row) if row else None

    @staticmethod
    def _ingest_summary(row: dict) -> dict[str, Any]:
        return {
            "ingest_id": row["id"],
            "feed_id": row["feed_id"],
            "path": row["path"],
            "valid_frames": row["valid_frames"],
            "empty_frames": row["empty_frames"],
            "bad_frames": row["bad_frames"],
            "formal_before": row["formal_before"],
            "formal_after": row["formal_after"],
        }

    # ---- 乙路径：裁定（一次记成无效，不得晋升） ----
    def adjudicate(self, *, event_id: int, actor: str) -> dict[str, Any]:
        with db.transaction() as conn:
            ev = conn.execute(
                "SELECT * FROM empty_frame_events WHERE id = ?", (event_id,)
            ).fetchone()
            if not ev:
                return {"ok": False, "error": "unknown_event"}
            if ev["path"] != PATH_B:
                return {"ok": False, "error": "not_adjudicable", "detail": "甲路径空帧已丢弃零增"}
            if ev["status"] != "draft":
                return {"ok": False, "error": "already_adjudicated", "status": ev["status"]}
            cur = conn.execute(
                """
                UPDATE empty_frame_events
                SET status = 'invalid', adjudicated_at = datetime('now')
                WHERE id = ? AND status = 'draft'
                """,
                (event_id,),
            )
            if cur.rowcount == 0:
                return {"ok": False, "error": "already_adjudicated", "status": "invalid"}
            if ev["refuse_id"] is not None:
                conn.execute(
                    "UPDATE refuse_frames SET adjudication = 'invalid' WHERE id = ?",
                    (ev["refuse_id"],),
                )
            BerthService(conn).audit(
                "empty_adjudicate", f"空帧事件{event_id} 裁定无效，不得晋升正式吊次", actor
            )
        return {"ok": True, "event_id": event_id, "status": "invalid"}

    # ---- 三面同源状态 ----
    def status(self, berth_id: int) -> dict[str, Any]:
        with db.transaction() as conn:
            policy_row = conn.execute(
                "SELECT path FROM shift_policies WHERE berth_id = ?", (berth_id,)
            ).fetchone()
            policy = policy_row["path"] if policy_row else None
            ev_rows = conn.execute(
                "SELECT status, COUNT(*) AS c FROM empty_frame_events WHERE berth_id = ? GROUP BY status",
                (berth_id,),
            ).fetchall()
            ev = {r["status"]: int(r["c"]) for r in ev_rows}
            g_rows = conn.execute(
                """
                SELECT adjudication, COUNT(*) AS c FROM refuse_frames
                WHERE berth_id = ? AND reason_code = 'empty_frame' GROUP BY adjudication
                """,
                (berth_id,),
            ).fetchall()
            gal = {r["adjudication"]: int(r["c"]) for r in g_rows}
            formal_total = self._formal_count(conn, berth_id)
            exp_row = conn.execute(
                "SELECT COALESCE(SUM(valid_frames), 0) AS v FROM stream_ingests WHERE berth_id = ?",
                (berth_id,),
            ).fetchone()
            expected_valid = int(exp_row["v"])
            act_row = conn.execute(
                """
                SELECT COUNT(*) AS c FROM formal_hoist_entries f
                JOIN stream_ingests s ON s.feed_id = f.feed_id
                WHERE s.berth_id = ?
                """,
                (berth_id,),
            ).fetchone()
            stream_formal = int(act_row["c"])
        empty_total = sum(ev.values())
        gallery_empty = sum(gal.values())
        ledger_ok = stream_formal == expected_valid
        if policy == PATH_B:
            events_ok = ev.get("dropped", 0) == 0
            gallery_ok = gallery_empty == empty_total
        else:
            events_ok = ev.get("draft", 0) == 0 and ev.get("invalid", 0) == 0
            gallery_ok = gallery_empty == 0
        consistent = ledger_ok and events_ok and gallery_ok
        return {
            "berth_id": berth_id,
            "policy": policy,
            "surfaces": {
                "empty_count": {
                    "total": empty_total,
                    "dropped": ev.get("dropped", 0),
                    "draft": ev.get("draft", 0),
                    "invalid": ev.get("invalid", 0),
                },
                "ledger": {
                    "formal_total": formal_total,
                    "stream_expected_valid": expected_valid,
                    "stream_formal_actual": stream_formal,
                },
                "gallery": {
                    "empty_total": gallery_empty,
                    "draft": gal.get("draft", 0),
                    "invalid": gal.get("invalid", 0),
                },
            },
            "checks": {
                "ledger_ok": ledger_ok,
                "events_ok": events_ok,
                "gallery_ok": gallery_ok,
            },
            "consistent": consistent,
        }

    def list_events(self, berth_id: int, limit: int = 50) -> list[dict[str, Any]]:
        with db.transaction() as conn:
            rows = conn.execute(
                """
                SELECT e.id, e.frame_index, e.frame_hex, e.path, e.status, e.refuse_id,
                       e.created_at, e.adjudicated_at, e.feed_id
                FROM empty_frame_events e
                WHERE e.berth_id = ? ORDER BY e.id DESC LIMIT ?
                """,
                (berth_id, limit),
            ).fetchall()
        return [dict(r) for r in rows]
