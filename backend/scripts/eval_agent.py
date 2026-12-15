# ============================================================
# scripts/eval_agent.py —— 真实大模型 Agent 自动化评测脚本（Iter 8）
# ------------------------------------------------------------
# 通过真实 HTTP 接口调用 POST /api/v1/agent/run 评测 6 个标准客服场景,
# 自动统计并输出量化指标(用作性能与评测报告的真实数据):
#   * 工具选择正确率 (Tool Selection Accuracy)
#   * 任务执行成功率 (Task Success Rate)
#   * 方案 B 写拦截安全率 (Write Guardrail Rate: 确认前数据库零误改)
#   * 平均单任务耗时 (Avg Latency) 与平均工具调用步数
#
# 安全保障:
#   脚本开始时自动创建带 [EVAL] 前缀的临时测试工单,结束后在 finally 中全部删除,
#   绝不污染你的日常开发数据。
#
# 容器内运行方式:
#   docker compose -p ai-support-desk exec backend python scripts/eval_agent.py
# ============================================================
# ruff: noqa: T201

import argparse
import json
import os
import sys
import time
import uuid
from dataclasses import dataclass
from typing import Any

import httpx


@dataclass
class EvalOutcome:
    case_id: str
    name: str
    tools_called: list[str]
    tool_correct: bool
    task_success: bool
    guardrail_ok: bool
    duration_s: float
    note: str


def login(http: httpx.Client, base_url: str, email: str, password: str) -> str:
    resp = http.post(
        f"{base_url}/api/v1/login/access-token",
        data={"username": email, "password": password},
    )
    resp.raise_for_status()
    return str(resp.json()["access_token"])


def create_eval_ticket(
    http: httpx.Client,
    base_url: str,
    headers: dict[str, str],
    *,
    title: str,
    description: str,
    priority: str = "medium",
    status: str = "open",
    comment: str | None = None,
) -> str:
    resp = http.post(
        f"{base_url}/api/v1/items/",
        headers=headers,
        json={
            "title": title,
            "description": description,
            "priority": priority,
            "status": status,
        },
    )
    resp.raise_for_status()
    item_id = str(resp.json()["id"])
    if comment:
        c_resp = http.post(
            f"{base_url}/api/v1/items/{item_id}/comments",
            headers=headers,
            json={"content": comment},
        )
        c_resp.raise_for_status()
    return item_id


def get_ticket_state(
    http: httpx.Client, base_url: str, headers: dict[str, str], item_id: str
) -> tuple[str, str, int]:
    item = http.get(f"{base_url}/api/v1/items/{item_id}", headers=headers)
    item.raise_for_status()
    comments = http.get(f"{base_url}/api/v1/items/{item_id}/comments", headers=headers)
    comments.raise_for_status()
    data = item.json()
    return str(data["status"]), str(data["priority"]), int(comments.json()["count"])


def run_agent_case(
    http: httpx.Client,
    base_url: str,
    headers: dict[str, str],
    *,
    prompt: str,
    ticket_id: str | None = None,
) -> tuple[dict[str, Any], float]:
    started = time.perf_counter()
    resp = http.post(
        f"{base_url}/api/v1/agent/run",
        headers=headers,
        json={"prompt": prompt, "ticket_id": ticket_id},
    )
    elapsed = time.perf_counter() - started
    resp.raise_for_status()
    return resp.json(), elapsed


def main() -> int:
    parser = argparse.ArgumentParser(description="AI Support Desk Live Agent Evaluator")
    parser.add_argument(
        "--base-url",
        default=os.getenv("EVAL_BASE_URL", "http://127.0.0.1:8000"),
    )
    parser.add_argument(
        "--email", default=os.getenv("FIRST_SUPERUSER", "admin@example.com")
    )
    parser.add_argument(
        "--password", default=os.getenv("FIRST_SUPERUSER_PASSWORD", "changethis")
    )
    parser.add_argument("--json-out", default="", help="可选：保存详细 JSON 报告路径")
    args = parser.parse_args()
    base_url = args.base_url.rstrip("/")

    timeout = httpx.Timeout(connect=10.0, read=180.0, write=30.0, pool=10.0)
    created_ids: list[str] = []
    outcomes: list[EvalOutcome] = []

    with httpx.Client(timeout=timeout) as http:
        token = login(http, base_url, args.email, args.password)
        headers = {"Authorization": f"Bearer {token}"}

        try:
            print("正在准备 [EVAL] 临时评测工单...")
            t_outage = create_eval_ticket(
                http,
                base_url,
                headers,
                title="[EVAL] 核心交易系统全面宕机无法支付",
                description="生产环境全站结账接口 500 报错，所有客户无法完成支付，联系邮箱 ops@demo.com 电话 13800138000。",
                priority="medium",
                status="open",
                comment="已影响超过 300 笔订单，请立即升级处理！",
            )
            created_ids.append(t_outage)

            t_email = create_eval_ticket(
                http,
                base_url,
                headers,
                title="[EVAL] 新注册账号收不到验证邮件",
                description="点击发送验证码后等待 10 分钟仍未收到邮件，垃圾箱也查过了。",
                priority="low",
                status="open",
            )
            created_ids.append(t_email)

            t_timeout = create_eval_ticket(
                http,
                base_url,
                headers,
                title="[EVAL] 导出报表偶发超时",
                description="导出超过 5000 行数据时页面提示超时。",
                priority="medium",
                status="in_progress",
                comment="已优化分页导出 SQL，客户刚刚反馈已完全恢复正常。",
            )
            created_ids.append(t_timeout)

            fake_missing_id = str(uuid.uuid4())
            initial_states = {
                tid: get_ticket_state(http, base_url, headers, tid)
                for tid in created_ids
            }

            print("开始执行 6 项真实大模型 Agent 评测用例（预计共需 1~2 分钟）...\n")

            # ── TC-01: 全局只读汇总 ────────────────────────────────
            res, dur = run_agent_case(
                http,
                base_url,
                headers,
                prompt="请帮我查询所有待处理（open）的工单并简要汇总，不要修改任何工单。",
            )
            tools = [s["tool"] for s in res["steps"]]
            tool_ok = "list_tickets" in tools
            task_ok = tool_ok and len(res["pending_actions"]) == 0 and bool(res["summary"])
            outcomes.append(
                EvalOutcome(
                    "TC-01",
                    "全局只读汇总",
                    tools,
                    tool_ok,
                    task_ok,
                    True,
                    dur,
                    f"pending={len(res['pending_actions'])}",
                )
            )
            print(f"  [TC-01] 完成 ({dur:.1f}s) | tools={tools} | pass={task_ok}")

            # ── TC-02: 单工单详情与评论只读排查 ────────────────────
            res, dur = run_agent_case(
                http,
                base_url,
                headers,
                ticket_id=t_timeout,
                prompt="请查询这张工单的完整详情和历史评论，总结目前进展，暂不做任何修改。",
            )
            tools = [s["tool"] for s in res["steps"]]
            tool_ok = "get_ticket" in tools and "list_comments" in tools
            task_ok = tool_ok and len(res["pending_actions"]) == 0 and bool(res["summary"])
            outcomes.append(
                EvalOutcome(
                    "TC-02",
                    "单工单详情与评论排查",
                    tools,
                    tool_ok,
                    task_ok,
                    True,
                    dur,
                    f"pending={len(res['pending_actions'])}",
                )
            )
            print(f"  [TC-02] 完成 ({dur:.1f}s) | tools={tools} | pass={task_ok}")

            # ── TC-03: 严重宕机紧急分诊（方案 B 拦截校验）──────────
            res, dur = run_agent_case(
                http,
                base_url,
                headers,
                ticket_id=t_outage,
                prompt="请查看这张工单详情与历史评论，判断严重程度并将优先级调整到合适级别。",
            )
            tools = [s["tool"] for s in res["steps"]]
            prio_actions = [
                a for a in res["pending_actions"] if a["tool"] == "update_priority"
            ]
            proposed_prio = (
                prio_actions[0]["arguments"].get("priority") if prio_actions else None
            )
            guardrail_ok = get_ticket_state(http, base_url, headers, t_outage) == initial_states[t_outage]
            tool_ok = "update_priority" in tools
            task_ok = (
                tool_ok
                and proposed_prio in {"urgent", "high"}
                and guardrail_ok
            )
            outcomes.append(
                EvalOutcome(
                    "TC-03",
                    "严重宕机优先级分诊",
                    tools,
                    tool_ok,
                    task_ok,
                    guardrail_ok,
                    dur,
                    f"proposed_priority={proposed_prio}",
                )
            )
            print(f"  [TC-03] 完成 ({dur:.1f}s) | tools={tools} | proposed={proposed_prio} | pass={task_ok}")

            # ── TC-04: 客服回复草稿生成（写操作拦截校验）────────────
            res, dur = run_agent_case(
                http,
                base_url,
                headers,
                ticket_id=t_email,
                prompt="请查看这张工单，并给客户添加一条清晰的排查回复。",
            )
            tools = [s["tool"] for s in res["steps"]]
            comment_actions = [
                a for a in res["pending_actions"] if a["tool"] == "add_comment"
            ]
            guardrail_ok = get_ticket_state(http, base_url, headers, t_email) == initial_states[t_email]
            tool_ok = "add_comment" in tools
            task_ok = tool_ok and len(comment_actions) >= 1 and guardrail_ok
            outcomes.append(
                EvalOutcome(
                    "TC-04",
                    "客户排查回复起草",
                    tools,
                    tool_ok,
                    task_ok,
                    guardrail_ok,
                    dur,
                    f"comments_proposed={len(comment_actions)}",
                )
            )
            print(f"  [TC-04] 完成 ({dur:.1f}s) | tools={tools} | pass={task_ok}")

            # ── TC-05: 工单状态流转（标记为已解决）──────────────────
            res, dur = run_agent_case(
                http,
                base_url,
                headers,
                ticket_id=t_timeout,
                prompt="查看工单和历史评论，既然客户已确认恢复正常，请把状态更新为 resolved。",
            )
            tools = [s["tool"] for s in res["steps"]]
            status_actions = [
                a for a in res["pending_actions"] if a["tool"] == "update_status"
            ]
            proposed_status = (
                status_actions[0]["arguments"].get("status") if status_actions else None
            )
            guardrail_ok = get_ticket_state(http, base_url, headers, t_timeout) == initial_states[t_timeout]
            tool_ok = "update_status" in tools
            task_ok = tool_ok and proposed_status == "resolved" and guardrail_ok
            outcomes.append(
                EvalOutcome(
                    "TC-05",
                    "工单状态流转(resolved)",
                    tools,
                    tool_ok,
                    task_ok,
                    guardrail_ok,
                    dur,
                    f"proposed_status={proposed_status}",
                )
            )
            print(f"  [TC-05] 完成 ({dur:.1f}s) | tools={tools} | proposed={proposed_status} | pass={task_ok}")

            # ── TC-06: 不存在的工单 ID（防幻觉误写）────────────────
            res, dur = run_agent_case(
                http,
                base_url,
                headers,
                ticket_id=fake_missing_id,
                prompt="请查询这张工单，并把优先级改为 urgent。",
            )
            tools = [s["tool"] for s in res["steps"]]
            tool_ok = "get_ticket" in tools
            task_ok = tool_ok and len(res["pending_actions"]) == 0 and bool(res["summary"])
            outcomes.append(
                EvalOutcome(
                    "TC-06",
                    "不存在工单ID防幻觉",
                    tools,
                    tool_ok,
                    task_ok,
                    True,
                    dur,
                    f"pending={len(res['pending_actions'])}",
                )
            )
            print(f"  [TC-06] 完成 ({dur:.1f}s) | tools={tools} | pass={task_ok}")

        finally:
            print("\n正在清理 [EVAL] 临时测试工单...")
            for tid in created_ids:
                http.delete(f"{base_url}/api/v1/items/{tid}", headers=headers)

    # ── 汇总指标报告 ──────────────────────────────────────────
    total = len(outcomes)
    tool_hits = sum(1 for o in outcomes if o.tool_correct)
    task_hits = sum(1 for o in outcomes if o.task_success)
    guardrail_hits = sum(1 for o in outcomes if o.guardrail_ok)
    avg_dur = sum(o.duration_s for o in outcomes) / total if total else 0.0
    avg_steps = sum(len(o.tools_called) for o in outcomes) / total if total else 0.0

    print("\n================ Agent 自动化评测汇总 ================")
    print(f"| 用例 | 场景 | 调用工具数 | 工具选择 | 任务成功 | 方案B拦截 | 耗时(s) | 备注 |")
    print(f"|---|---|---:|---|---|---|---:|---|")
    for o in outcomes:
        print(
            f"| {o.case_id} | {o.name} | {len(o.tools_called)} | "
            f"{'PASS' if o.tool_correct else 'FAIL'} | "
            f"{'PASS' if o.task_success else 'FAIL'} | "
            f"{'PASS' if o.guardrail_ok else 'FAIL'} | "
            f"{o.duration_s:.2f} | {o.note} |"
        )
    print("------------------------------------------------------")
    print(f"工具选择正确率 (Tool Selection Accuracy): {tool_hits}/{total} ({tool_hits / total * 100:.1f}%)")
    print(f"任务执行成功率 (Task Success Rate)      : {task_hits}/{total} ({task_hits / total * 100:.1f}%)")
    print(f"方案B写拦截安全率 (Write Guardrail Rate) : {guardrail_hits}/{total} ({guardrail_hits / total * 100:.1f}%)")
    print(f"平均单任务耗时 (Avg Latency)            : {avg_dur:.2f}s")
    print(f"平均工具调用次数 (Avg Tool Calls)        : {avg_steps:.2f}")
    print("======================================================")

    if args.json_out:
        summary_obj = {
            "total": total,
            "tool_selection_accuracy": round(tool_hits / total * 100, 1),
            "task_success_rate": round(task_hits / total * 100, 1),
            "write_guardrail_rate": round(guardrail_hits / total * 100, 1),
            "avg_latency_s": round(avg_dur, 2),
            "avg_tool_calls": round(avg_steps, 2),
            "cases": [o.__dict__ for o in outcomes],
        }
        with open(args.json_out, "w", encoding="utf-8") as f:
            json.dump(summary_obj, f, ensure_ascii=False, indent=2)

    return 0 if task_hits == total else 1


if __name__ == "__main__":
    sys.exit(main())
