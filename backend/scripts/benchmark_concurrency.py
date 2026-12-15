# ============================================================
# scripts/benchmark_concurrency.py —— 10 / 50 / 100 并发阶梯压测器（Iter 8）
# ------------------------------------------------------------
# 基于项目原生 Python 3.14 + asyncio + httpx.AsyncClient 实现(零新增依赖),
# 与 perf/locustfile.py 采用完全一致的混合业务配比,自动阶梯压测
# 10、50、100 三个并发档位,精准统计:
#   * 总请求数 (Total Requests)
#   * 吞吐量 (Throughput, req/s)
#   * 平均响应时间 (Avg ms) / P50 / P95 / P99 (ms)
#   * 错误率 (Error Rate %)
#
# 安全保障:
#   压测种子工单和写操作产生的工单全部在结束时自动清理,不污染开发库。
#
# 容器内运行方式:
#   docker compose -p ai-support-desk exec backend python scripts/benchmark_concurrency.py
# ============================================================
# ruff: noqa: T201

import argparse
import asyncio
import math
import os
import random
import sys
import time
import uuid
from collections import defaultdict
from dataclasses import dataclass

import httpx


@dataclass
class Sample:
    endpoint: str
    latency_ms: float
    ok: bool


def percentile(sorted_vals: list[float], pct: float) -> float:
    if not sorted_vals:
        return 0.0
    idx = min(len(sorted_vals) - 1, max(0, math.ceil(len(sorted_vals) * pct / 100.0) - 1))
    return sorted_vals[idx]


def summarize(samples: list[Sample], duration_s: float) -> dict[str, float | int]:
    total = len(samples)
    errors = sum(1 for s in samples if not s.ok)
    latencies = sorted(s.latency_ms for s in samples)
    avg_ms = sum(latencies) / total if total else 0.0
    return {
        "total": total,
        "errors": errors,
        "error_rate": (errors / total * 100.0) if total else 0.0,
        "rps": total / duration_s if duration_s > 0 else 0.0,
        "avg_ms": avg_ms,
        "p50_ms": percentile(latencies, 50),
        "p95_ms": percentile(latencies, 95),
        "p99_ms": percentile(latencies, 99),
    }


async def run_one_iteration(
    client: httpx.AsyncClient,
    headers: dict[str, str],
    seed_ids: list[str],
    samples: list[Sample],
) -> None:
    """按 45% 列表读 / 20% 评论读 / 20% MCP 读 / 15% 写闭环的权重随机发起业务请求。"""
    roll = random.random()

    if roll < 0.45:
        status = random.choice(["", "open", "in_progress", "resolved"])
        url = f"/api/v1/items/?skip=0&limit=20&status={status}" if status else "/api/v1/items/?skip=0&limit=20"
        t0 = time.perf_counter()
        try:
            r = await client.get(url, headers=headers)
            ok = r.status_code == 200
        except httpx.HTTPError:
            ok = False
        samples.append(Sample("GET /api/v1/items/", (time.perf_counter() - t0) * 1000, ok))

    elif roll < 0.65:
        tid = random.choice(seed_ids)
        t0 = time.perf_counter()
        try:
            r = await client.get(f"/api/v1/items/{tid}/comments", headers=headers)
            ok = r.status_code == 200
        except httpx.HTTPError:
            ok = False
        samples.append(
            Sample("GET /api/v1/items/{id}/comments", (time.perf_counter() - t0) * 1000, ok)
        )

    elif roll < 0.85:
        payload = random.choice(
            [
                {
                    "jsonrpc": "2.0",
                    "id": 1,
                    "method": "tools/call",
                    "params": {"name": "list_tickets", "arguments": {"limit": 10}},
                },
                {
                    "jsonrpc": "2.0",
                    "id": 2,
                    "method": "resources/read",
                    "params": {"uri": "tickets://summary"},
                },
            ]
        )
        t0 = time.perf_counter()
        try:
            r = await client.post("/api/v1/mcp", headers=headers, json=payload)
            ok = r.status_code == 200 and "result" in r.json()
        except (httpx.HTTPError, ValueError):
            ok = False
        samples.append(Sample("POST /api/v1/mcp (read)", (time.perf_counter() - t0) * 1000, ok))

    else:
        # 完整写操作闭环(创建 -> 更新 -> 删除),确保压测结束后无残留脏数据
        suffix = uuid.uuid4().hex[:8]
        t0 = time.perf_counter()
        item_id: str | None = None
        try:
            r_create = await client.post(
                "/api/v1/items/",
                headers=headers,
                json={
                    "title": f"[BENCH] {suffix}",
                    "description": "Concurrency benchmark write item",
                    "priority": "medium",
                },
            )
            ok = r_create.status_code == 200
            if ok:
                item_id = r_create.json()["id"]
        except (httpx.HTTPError, ValueError, KeyError):
            ok = False
        samples.append(Sample("POST /api/v1/items/", (time.perf_counter() - t0) * 1000, ok))

        if item_id:
            t1 = time.perf_counter()
            try:
                r_upd = await client.put(
                    f"/api/v1/items/{item_id}",
                    headers=headers,
                    json={"status": "in_progress", "priority": "high"},
                )
                ok_u = r_upd.status_code == 200
            except httpx.HTTPError:
                ok_u = False
            samples.append(
                Sample("PUT /api/v1/items/{id}", (time.perf_counter() - t1) * 1000, ok_u)
            )

            t2 = time.perf_counter()
            try:
                r_del = await client.delete(f"/api/v1/items/{item_id}", headers=headers)
                ok_d = r_del.status_code == 200
            except httpx.HTTPError:
                ok_d = False
            samples.append(
                Sample("DELETE /api/v1/items/{id}", (time.perf_counter() - t2) * 1000, ok_d)
            )


async def run_stage(
    base_url: str,
    headers: dict[str, str],
    seed_ids: list[str],
    concurrency: int,
    duration_s: float,
) -> tuple[dict[str, float | int], dict[str, dict[str, float | int]]]:
    samples: list[Sample] = []
    limits = httpx.Limits(
        max_connections=concurrency + 20,
        max_keepalive_connections=concurrency,
    )
    timeout = httpx.Timeout(connect=10.0, read=30.0, write=15.0, pool=15.0)
    deadline = time.perf_counter() + duration_s
    started = time.perf_counter()

    async with httpx.AsyncClient(
        base_url=base_url, limits=limits, timeout=timeout
    ) as client:
        async def worker() -> None:
            while time.perf_counter() < deadline:
                await run_one_iteration(client, headers, seed_ids, samples)

        await asyncio.gather(*(worker() for _ in range(concurrency)))

    actual_duration = time.perf_counter() - started
    overall = summarize(samples, actual_duration)

    by_ep_samples: dict[str, list[Sample]] = defaultdict(list)
    for s in samples:
        by_ep_samples[s.endpoint].append(s)
    by_endpoint = {
        ep: summarize(ep_samples, actual_duration)
        for ep, ep_samples in sorted(by_ep_samples.items())
    }
    return overall, by_endpoint


async def async_main(
    base_url: str, email: str, password: str, levels: list[int], duration_s: float
) -> int:
    seed_ids: list[str] = []
    async with httpx.AsyncClient(base_url=base_url, timeout=15.0) as setup_client:
        login_resp = await setup_client.post(
            "/api/v1/login/access-token",
            data={"username": email, "password": password},
        )
        login_resp.raise_for_status()
        token = login_resp.json()["access_token"]
        headers = {"Authorization": f"Bearer {token}"}

        # 创建 3 条临时压测种子工单及评论
        try:
            for idx in range(3):
                r = await setup_client.post(
                    "/api/v1/items/",
                    headers=headers,
                    json={
                        "title": f"[BENCH-SEED-{idx}] 性能压测种子工单",
                        "description": "压测期间供只读查询抽样使用，结束后自动删除。",
                        "priority": "medium",
                    },
                )
                r.raise_for_status()
                tid = r.json()["id"]
                seed_ids.append(tid)
                await setup_client.post(
                    f"/api/v1/items/{tid}/comments",
                    headers=headers,
                    json={"content": "压测种子评论内容"},
                )

            stage_summaries: list[tuple[int, dict[str, float | int]]] = []
            highest_breakdown: dict[str, dict[str, float | int]] = {}

            for conc in levels:
                print(f"正在执行 {conc} 并发压测（持续 {duration_s:.0f} 秒）...")
                overall, by_ep = await run_stage(
                    base_url, headers, seed_ids, conc, duration_s
                )
                stage_summaries.append((conc, overall))
                highest_breakdown = by_ep
                print(
                    f"  -> 完成: requests={overall['total']}, "
                    f"RPS={overall['rps']:.1f}/s, "
                    f"Avg={overall['avg_ms']:.1f}ms, "
                    f"P95={overall['p95_ms']:.1f}ms, "
                    f"Error={overall['error_rate']:.2f}%"
                )

            print("\n================ 并发性能阶梯汇总 ================")
            print("| 并发数 | 总请求数 | 吞吐量 (RPS) | 平均耗时 (ms) | P50 (ms) | P95 (ms) | P99 (ms) | 错误率 |")
            print("|---:|---:|---:|---:|---:|---:|---:|---:|")
            for conc, st in stage_summaries:
                print(
                    f"| {conc} | {st['total']} | {st['rps']:.1f} | {st['avg_ms']:.1f} | "
                    f"{st['p50_ms']:.1f} | {st['p95_ms']:.1f} | {st['p99_ms']:.1f} | "
                    f"{st['error_rate']:.2f}% |"
                )

            print(f"\n================ 最高档位 ({levels[-1]} 并发) 分接口明细 ================")
            print("| 接口 | 请求数 | 吞吐量 (RPS) | 平均耗时 (ms) | P95 (ms) | 错误率 |")
            print("|---|---:|---:|---:|---:|---:|")
            for ep, st in highest_breakdown.items():
                print(
                    f"| `{ep}` | {st['total']} | {st['rps']:.1f} | "
                    f"{st['avg_ms']:.1f} | {st['p95_ms']:.1f} | {st['error_rate']:.2f}% |"
                )
            print("======================================================")
        finally:
            for tid in seed_ids:
                try:
                    await setup_client.delete(f"/api/v1/items/{tid}", headers=headers)
                except httpx.HTTPError:
                    pass
            # 清理历史中断遗留的 [BENCH-SEED-*] 临时压测工单
            try:
                resp_all = await setup_client.get(
                    "/api/v1/items/?skip=0&limit=100", headers=headers
                )
                if resp_all.status_code == 200:
                    for item in resp_all.json().get("data", []):
                        if str(item.get("title", "")).startswith("[BENCH"):
                            await setup_client.delete(
                                f"/api/v1/items/{item['id']}", headers=headers
                            )
            except httpx.HTTPError:
                pass
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description="10/50/100 Concurrency Benchmark Runner")
    parser.add_argument(
        "--base-url",
        default=os.getenv("BENCH_BASE_URL", "http://127.0.0.1:8000"),
    )
    parser.add_argument(
        "--email", default=os.getenv("FIRST_SUPERUSER", "admin@example.com")
    )
    parser.add_argument(
        "--password", default=os.getenv("FIRST_SUPERUSER_PASSWORD", "changethis")
    )
    parser.add_argument(
        "--levels",
        default="10,50,100",
        help="逗号分隔的并发档位(默认 10,50,100)",
    )
    parser.add_argument(
        "--duration",
        type=float,
        default=15.0,
        help="每个并发档位的持续压测秒数(默认 15 秒)",
    )
    args = parser.parse_args()
    levels = [int(x.strip()) for x in args.levels.split(",") if x.strip()]
    return asyncio.run(
        async_main(
            args.base_url.rstrip("/"), args.email, args.password, levels, args.duration
        )
    )


if __name__ == "__main__":
    sys.exit(main())
