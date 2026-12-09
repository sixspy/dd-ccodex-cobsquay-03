#!/usr/bin/env python3
"""空帧风暴压测（打活服务）：零崩溃，内存尖峰不得越线。

用法：
    python scripts/stress_empty_storm.py --url http://127.0.0.1:14811 --server-pid 1234

判定：
- 全部请求 HTTP 200 且业务 ok，结束后 /api/meta/health 仍 ok（零崩溃）；
- 服务端 RSS 尖峰 < --rss-budget-mb（给了 --server-pid 才测）；
- 终态三面同源一致（status.consistent 为真）。
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import urllib.request

BERTH_C3 = 4  # 丙三泊位 · 集装箱深槽
BERTH_B1 = 3


def http(base: str, path: str, token: str | None = None, body: dict | None = None) -> dict:
    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(base + path, data=data, method="POST" if body is not None else "GET")
    req.add_header("Content-Type", "application/json")
    if token:
        req.add_header("Authorization", f"Bearer {token}")
    with urllib.request.urlopen(req, timeout=120) as resp:
        return json.loads(resp.read().decode())


def rss_mb(pid: int) -> float:
    with open(f"/proc/{pid}/status", "r", encoding="utf-8") as f:
        for line in f:
            if line.startswith("VmRSS"):
                return int(line.split()[1]) / 1024.0
    raise RuntimeError(f"pid {pid} 无 VmRSS（进程已退出？）")


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--url", default="http://127.0.0.1:14811")
    ap.add_argument("--server-pid", type=int, default=None)
    ap.add_argument("--rounds", type=int, default=4)
    ap.add_argument("--empties", type=int, default=50_000, help="每轮空帧数（甲路径）")
    ap.add_argument("--b-empties", type=int, default=2_000, help="乙路径廊草稿风暴")
    ap.add_argument("--rss-budget-mb", type=float, default=128.0)
    args = ap.parse_args()

    failures: list[str] = []
    login = http(args.url, "/api/auth/login", body={"username": "quay01", "password": "quay01"})
    token = login["token"]

    rss_before = rss_mb(args.server_pid) if args.server_pid else None

    # 甲路径风暴：多轮纯空帧流，册面必须零增
    pol = http(args.url, "/api/hoist/empty-frame/policy", token,
               {"berth_id": BERTH_C3, "path": "A"})
    if not pol.get("ok") and pol.get("error") != "policy_locked":
        failures.append(f"甲路径选定失败: {pol}")
    total_empty = 0
    for r in range(args.rounds):
        n = args.empties + r  # 每轮流不同，避开去重
        body = http(args.url, "/api/hoist/empty-frame/ingest", token, {
            "berth_id": BERTH_C3, "hoist_label": f"STORM-A-{r}",
            "stream_hex": "c0" * (n + 1),
        })
        if not body.get("ok"):
            failures.append(f"甲轮{r} 投喂失败: {body}")
            break
        if body["empty_frames"] != n or body["formal_after"] != body["formal_before"]:
            failures.append(f"甲轮{r} 计数错: {body}")
        total_empty += n

    # 乙路径风暴：廊草稿逐条落账
    polb = http(args.url, "/api/hoist/empty-frame/policy", token,
                {"berth_id": BERTH_B1, "path": "B"})
    if not polb.get("ok") and polb.get("error") != "policy_locked":
        failures.append(f"乙路径选定失败: {polb}")
    bb = http(args.url, "/api/hoist/empty-frame/ingest", token, {
        "berth_id": BERTH_B1, "hoist_label": "STORM-B",
        "stream_hex": "c0" * (args.b_empties + 1),
    })
    if not bb.get("ok") or bb["empty_frames"] != args.b_empties:
        failures.append(f"乙风暴失败: {bb}")

    # 终态三面同源
    sta = http(args.url, f"/api/hoist/empty-frame/status?berth_id={BERTH_C3}", token)
    stb = http(args.url, f"/api/hoist/empty-frame/status?berth_id={BERTH_B1}", token)
    if not sta.get("consistent"):
        failures.append(f"甲泊位三面不一致: {sta}")
    if not stb.get("consistent"):
        failures.append(f"乙泊位三面不一致: {stb}")

    # 零崩溃：服务仍活
    health = http(args.url, "/api/meta/health", token)
    if health.get("status") != "ok":
        failures.append(f"健康检查失败: {health}")
    if args.server_pid:
        try:
            os.kill(args.server_pid, 0)
        except OSError:
            failures.append("服务进程已消失（崩溃）")
        spike = rss_mb(args.server_pid) - (rss_before or 0)
        if spike >= args.rss_budget_mb:
            failures.append(f"内存尖峰越线: +{spike:.1f}MB >= {args.rss_budget_mb}MB")
    else:
        spike = None

    print(f"STORM_A_EMPTIES={total_empty}")
    print(f"STORM_B_EMPTIES={args.b_empties}")
    print(f"A_CONSISTENT={sta.get('consistent')} B_CONSISTENT={stb.get('consistent')}")
    if spike is not None:
        print(f"SERVER_RSS_SPIKE_MB={spike:.1f} BUDGET={args.rss_budget_mb}")
    if failures:
        for f in failures:
            print("FAIL:", f)
        print("STORM_GATE=FAIL")
        return 1
    print("STORM_GATE=PASS")
    return 0


if __name__ == "__main__":
    sys.exit(main())
