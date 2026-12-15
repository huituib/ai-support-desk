# ============================================================
# core/agent.py —— 原生 Python + Function Calling 工单处理 Agent(方案 B)
# ------------------------------------------------------------
# 核心机制(无黑盒框架,完全透明可控):
#   1. run_ticket_agent()         多轮 Function Calling 决策循环:
#      * 最多执行 max_steps 轮(默认 5 轮,防死循环烧 Token)
#      * 只读工具(get_ticket / list_comments / list_tickets)自动执行并回传脱敏结果
#      * 写工具(update_priority / update_status / add_comment)拦截预检后进入
#        pending_actions 待人工确认清单,绝不在循环里直接改库
#      * 全程记录每一步工具名、参数、状态、耗时(ms)到 steps 轨迹列表
#   2. execute_confirmed_actions() 人工确认执行器:
#      * 对前端确认提交的写操作二次校验工具白名单、参数与 current_user 权限
#      * 逐条真正落库并返回每条执行结果
# ============================================================

import json
import time
import uuid
from typing import Any

from sqlmodel import Session

from app.core import ai
from app.core.ticket_tools import (
    AGENT_TOOL_SCHEMAS,
    READ_TOOLS,
    WRITE_TOOLS,
    ToolExecutionError,
    validate_and_summarize_write_action,
)
from app.models import (
    AgentActionResult,
    AgentPendingAction,
    AgentRunResponse,
    AgentToolStep,
    User,
)

AGENT_SYSTEM_PROMPT = (
    "你是智能工单处理系统（ai-support-desk）的 AI 客服 Agent。"
    "你可以通过工具自主查询工单与历史评论，分析问题并提出处理方案。\n"
    "工作规范：\n"
    "1. 在做判断前，先主动调用只读工具（get_ticket / list_comments / list_tickets）核实事实，不要凭空猜测；\n"
    "2. 如果需要修改优先级、修改状态或向客户发送回复，请直接调用对应的写工具"
    "（update_priority / update_status / add_comment）；系统会自动把写操作登记为“待人工确认”，"
    "不会未经批准直接修改数据库；\n"
    "3. 同一张工单不要重复提出完全相同的写操作；\n"
    "4. 信息收集与处理建议提议完成后，用与用户相同的语言输出一份简洁清晰的分析结论与行动摘要。"
)


def _preview_json(data: Any, max_len: int = 240) -> str:
    text = json.dumps(data, ensure_ascii=False)
    if len(text) <= max_len:
        return text
    return f"{text[:max_len]}..."


def run_ticket_agent(
    *,
    session: Session,
    current_user: User,
    prompt: str,
    ticket_id: uuid.UUID | None = None,
    max_steps: int = 5,
) -> AgentRunResponse:
    """执行方案 B 多轮 Function Calling 决策循环(只读自动跑,写操作拦截待确认)。"""
    safe_prompt = ai.redact_pii(prompt.strip())
    user_content = safe_prompt
    if ticket_id is not None:
        user_content = (
            f"当前聚焦工单 ID: {ticket_id}\n"
            f"用户指令: {safe_prompt}"
        )

    messages: list[dict[str, Any]] = [
        {"role": "system", "content": AGENT_SYSTEM_PROMPT},
        {"role": "user", "content": user_content},
    ]

    steps: list[AgentToolStep] = []
    pending_actions: list[AgentPendingAction] = []
    final_summary = ""
    reached_max_steps = False

    for step_num in range(1, max_steps + 1):
        assistant_msg = ai.chat_completion_raw(
            messages, tools=AGENT_TOOL_SCHEMAS, temperature=0.2
        )
        tool_calls = assistant_msg.get("tool_calls") or []

        # 把本轮 assistant 消息完整保留进历史(含 tool_calls,OpenAI/DeepSeek 协议要求)
        stored_assistant: dict[str, Any] = {
            "role": "assistant",
            "content": assistant_msg.get("content"),
        }
        if tool_calls:
            stored_assistant["tool_calls"] = tool_calls
        messages.append(stored_assistant)

        # 没有再发起工具调用 → 模型已给出最终总结,结束循环
        if not tool_calls:
            final_summary = str(assistant_msg.get("content") or "").strip()
            break

        for tool_call in tool_calls:
            started = time.perf_counter()
            call_id = str(tool_call.get("id") or f"call_{step_num}")
            fn_obj = tool_call.get("function") or {}
            func_name = str(fn_obj.get("name") or "")
            raw_args = fn_obj.get("arguments") or "{}"

            # 1. 解析参数 JSON(若模型吐出坏 JSON,优雅返回错误让模型自纠)
            try:
                parsed_args = json.loads(raw_args)
                if not isinstance(parsed_args, dict):
                    raise ValueError("Tool arguments must be a JSON object.")
            except (json.JSONDecodeError, ValueError) as exc:
                err_payload = {"error": f"Invalid tool arguments JSON: {exc}"}
                elapsed_ms = int((time.perf_counter() - started) * 1000)
                steps.append(
                    AgentToolStep(
                        step=step_num,
                        tool=func_name or "unknown",
                        mode="unknown",
                        arguments={},
                        status="error",
                        result_preview=_preview_json(err_payload),
                        duration_ms=elapsed_ms,
                    )
                )
                messages.append(
                    {
                        "role": "tool",
                        "tool_call_id": call_id,
                        "content": json.dumps(err_payload, ensure_ascii=False),
                    }
                )
                continue

            # 2. 按读写分离策略分发执行
            if func_name in READ_TOOLS:
                tool_fn = READ_TOOLS[func_name]
                try:
                    result = tool_fn(
                        session=session, current_user=current_user, **parsed_args
                    )
                    step_status = "ok"
                except (ToolExecutionError, TypeError) as exc:
                    result = {"error": str(exc)}
                    step_status = "error"

                elapsed_ms = int((time.perf_counter() - started) * 1000)
                steps.append(
                    AgentToolStep(
                        step=step_num,
                        tool=func_name,
                        mode="read",
                        arguments=parsed_args,
                        status=step_status,
                        result_preview=_preview_json(result),
                        duration_ms=elapsed_ms,
                    )
                )
                messages.append(
                    {
                        "role": "tool",
                        "tool_call_id": call_id,
                        "content": json.dumps(result, ensure_ascii=False),
                    }
                )

            elif func_name in WRITE_TOOLS:
                # 方案 B 核心护栏:绝不直接写库,预检后登记进 pending_actions 等待人工确认
                try:
                    normalized_args, summary = validate_and_summarize_write_action(
                        session=session,
                        current_user=current_user,
                        tool_name=func_name,
                        arguments=parsed_args,
                    )
                    pending_actions.append(
                        AgentPendingAction(
                            tool=func_name,  # type: ignore[arg-type]
                            arguments=normalized_args,
                            summary=summary,
                        )
                    )
                    result = {
                        "status": "pending_confirmation",
                        "summary": summary,
                        "message": "该写操作已加入待人工确认清单，尚未写入数据库。",
                    }
                    step_status = "pending_confirmation"
                except ToolExecutionError as exc:
                    result = {"error": str(exc)}
                    step_status = "error"

                elapsed_ms = int((time.perf_counter() - started) * 1000)
                steps.append(
                    AgentToolStep(
                        step=step_num,
                        tool=func_name,
                        mode="write_proposed",
                        arguments=parsed_args,
                        status=step_status,
                        result_preview=_preview_json(result),
                        duration_ms=elapsed_ms,
                    )
                )
                messages.append(
                    {
                        "role": "tool",
                        "tool_call_id": call_id,
                        "content": json.dumps(result, ensure_ascii=False),
                    }
                )

            else:
                result = {"error": f"Unknown tool: {func_name}"}
                elapsed_ms = int((time.perf_counter() - started) * 1000)
                steps.append(
                    AgentToolStep(
                        step=step_num,
                        tool=func_name or "unknown",
                        mode="unknown",
                        arguments=parsed_args,
                        status="error",
                        result_preview=_preview_json(result),
                        duration_ms=elapsed_ms,
                    )
                )
                messages.append(
                    {
                        "role": "tool",
                        "tool_call_id": call_id,
                        "content": json.dumps(result, ensure_ascii=False),
                    }
                )
    else:
        # 跑满 max_steps 轮仍未停止 → 触发最大轮数护栏,安全收尾
        reached_max_steps = True
        if not final_summary:
            final_summary = (
                f"已达到最大决策轮数上限（{max_steps} 轮），请查看已收集的工具执行记录与待确认操作清单。"
            )

    return AgentRunResponse(
        summary=final_summary or "已完成分析，请查看下方待确认操作清单。",
        steps=steps,
        pending_actions=pending_actions,
        reached_max_steps=reached_max_steps,
    )


def execute_confirmed_actions(
    *,
    session: Session,
    current_user: User,
    actions: list[AgentPendingAction],
) -> list[AgentActionResult]:
    """人工确认后真正执行写操作(每条均二次校验工具白名单、参数与 current_user 权限)。"""
    results: list[AgentActionResult] = []
    for action in actions:
        try:
            normalized_args, summary = validate_and_summarize_write_action(
                session=session,
                current_user=current_user,
                tool_name=action.tool,
                arguments=action.arguments,
            )
            tool_fn = WRITE_TOOLS[action.tool]
            tool_fn(session=session, current_user=current_user, **normalized_args)
            results.append(
                AgentActionResult(
                    tool=action.tool,
                    arguments=normalized_args,
                    success=True,
                    detail=f"执行成功：{summary}",
                )
            )
        except (ToolExecutionError, TypeError) as exc:
            results.append(
                AgentActionResult(
                    tool=action.tool,
                    arguments=action.arguments,
                    success=False,
                    detail=str(exc),
                )
            )
    return results
