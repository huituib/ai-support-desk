# ============================================================
# perf/locustfile.py —— 标准 Locust 并发性能压测脚本（Iter 8）
# ------------------------------------------------------------
# 模拟真实智能工单系统混合业务流量（读多写少 + MCP 协议调用）:
#   * 权重 45%: GET  /api/v1/items/                  工单列表查询
#   * 权重 20%: GET  /api/v1/items/{id}/comments     工单详情与评论查询
#   * 权重 20%: POST /api/v1/mcp                     MCP 工具与统计资源调用
#   * 权重 15%: POST -> PUT -> DELETE /api/v1/items/ 写操作全生命周期（自清零脏数据）
#
# 标准 Locust 运行示例（需安装 locust）:
#   locust -f backend/perf/locustfile.py --host http://localhost:8000 `
#     --headless -u 50 -r 10 -t 30s
#
# 若当前为 Python 3.14 环境未安装 gevent/locust,请使用同配比的原生并发压测器:
#   docker compose -p ai-support-desk exec backend python scripts/benchmark_concurrency.py
# ============================================================

import os
import random
import uuid

from locust import HttpUser, between, task


class SupportDeskUser(HttpUser):
    wait_time = between(0.05, 0.2)

    def on_start(self) -> None:
        email = os.getenv("FIRST_SUPERUSER", "admin@example.com")
        password = os.getenv("FIRST_SUPERUSER_PASSWORD", "changethis")
        resp = self.client.post(
            "/api/v1/login/access-token",
            data={"username": email, "password": password},
            name="POST /api/v1/login/access-token",
        )
        resp.raise_for_status()
        token = resp.json()["access_token"]
        self.headers = {"Authorization": f"Bearer {token}"}

        # 拉取已有工单 ID 池供只读接口抽样
        items_resp = self.client.get(
            "/api/v1/items/?skip=0&limit=20",
            headers=self.headers,
            name="GET /api/v1/items/ (warmup)",
        )
        items = items_resp.json().get("data", []) if items_resp.ok else []
        self.ticket_ids = [item["id"] for item in items]

    @task(9)
    def list_items(self) -> None:
        status = random.choice(["", "open", "in_progress", "resolved"])
        query = f"?skip=0&limit=20&status={status}" if status else "?skip=0&limit=20"
        self.client.get(
            f"/api/v1/items/{query}",
            headers=self.headers,
            name="GET /api/v1/items/",
        )

    @task(4)
    def read_ticket_comments(self) -> None:
        if not self.ticket_ids:
            return
        tid = random.choice(self.ticket_ids)
        self.client.get(
            f"/api/v1/items/{tid}/comments",
            headers=self.headers,
            name="GET /api/v1/items/{id}/comments",
        )

    @task(4)
    def call_mcp_read_endpoint(self) -> None:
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
        self.client.post(
            "/api/v1/mcp",
            headers=self.headers,
            json=payload,
            name="POST /api/v1/mcp (read)",
        )

    @task(3)
    def ticket_write_lifecycle(self) -> None:
        suffix = uuid.uuid4().hex[:8]
        create_resp = self.client.post(
            "/api/v1/items/",
            headers=self.headers,
            json={
                "title": f"[LOCUST] Load test ticket {suffix}",
                "description": "Automated load test write lifecycle",
                "priority": "medium",
            },
            name="POST /api/v1/items/",
        )
        if not create_resp.ok:
            return
        item_id = create_resp.json()["id"]
        self.client.put(
            f"/api/v1/items/{item_id}",
            headers=self.headers,
            json={"status": "in_progress", "priority": "high"},
            name="PUT /api/v1/items/{id}",
        )
        self.client.delete(
            f"/api/v1/items/{item_id}",
            headers=self.headers,
            name="DELETE /api/v1/items/{id}",
        )
