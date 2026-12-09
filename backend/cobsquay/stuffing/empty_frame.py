"""刀3 主链路核心：双 END 空帧识别与流切分。

SLIP 界：END=0xC0。两枚 END 紧贴在一起、中间没有吊具载荷，即为空帧
（空吊），不是有效吊次。本模块只做识别与切分，不写库；记账策略
（甲/乙路径）见 cobsquay.hoist.empty_frame_service。
"""

from __future__ import annotations

from typing import Any, Iterator

from cobsquay.stuffing.cobs import unwrap_telemetry_cobs_slip
from cobsquay.stuffing.slip import END_BYTE

END = bytes([END_BYTE])

# 段类型
SEG_FRAME = "frame"  # 两 END 之间有载荷
SEG_EMPTY = "empty"  # 两 END 紧贴，中间无载荷 → 空帧（空吊）
SEG_HEAD = "head"    # 首个 END 之前的裸字节（缺起始 END）
SEG_TAIL = "tail"    # 末个 END 之后的裸字节（缺结束 END）

EMPTY_FRAME_HEX = "c0c0"


def iter_segments(stream: bytes) -> Iterator[tuple[str, bytes]]:
    """把 SLIP 字节流切成段，流式产出，不为风暴流驻留大列表。

    相邻两枚 END 夹出的内容即一帧；内容为空即双 END 空帧。
    首枚 END 之前的裸字节为 head，末枚 END 之后的裸字节为 tail。
    """
    n = len(stream)
    prev_end = -1
    pos = 0
    while True:
        nxt = stream.find(END, pos)
        if nxt == -1:
            if pos < n:
                yield (SEG_TAIL, stream[pos:])
            return
        if prev_end == -1:
            if nxt > 0:
                yield (SEG_HEAD, stream[:nxt])
        else:
            chunk = stream[prev_end + 1:nxt]
            if chunk:
                yield (SEG_FRAME, chunk)
            else:
                yield (SEG_EMPTY, b"")
        prev_end = nxt
        pos = nxt + 1


def decode_frame_chunk(chunk: bytes) -> tuple[bytes, str | None]:
    """解码一段帧内容：与主链路同源，补回两枚 END 后走 COBS+SLIP 解帧。"""
    return unwrap_telemetry_cobs_slip(END + chunk + END)


def analyze_stream(stream: bytes) -> dict[str, Any]:
    """干跑分析（沙箱/探测用）：只分类计数，不写任何账。"""
    valid = 0
    empty = 0
    bad = 0
    details: list[dict[str, Any]] = []
    for idx, (kind, chunk) in enumerate(iter_segments(stream)):
        if kind == SEG_EMPTY:
            empty += 1
            if len(details) < 50:
                details.append({"index": idx, "kind": "empty", "frame_hex": EMPTY_FRAME_HEX})
            continue
        if kind == SEG_FRAME:
            _, err = decode_frame_chunk(chunk)
            if err is None:
                valid += 1
                if len(details) < 50:
                    details.append({"index": idx, "kind": "valid", "payload_len": len(chunk)})
            else:
                bad += 1
                if len(details) < 50:
                    details.append({"index": idx, "kind": "bad", "error": err})
            continue
        # head / tail 裸字节：不成帧
        bad += 1
        if len(details) < 50:
            details.append({"index": idx, "kind": kind, "error": f"missing_{kind}_end"})
    return {
        "segments": valid + empty + bad,
        "valid_frames": valid,
        "empty_frames": empty,
        "bad_frames": bad,
        "details": details,
    }
