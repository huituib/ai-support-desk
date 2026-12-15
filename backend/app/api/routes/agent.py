# ============================================================
# api/routes/agent.py —— 智能工单处理 Agent 路由(方案 B)
# ------------------------------------------------------------
# 提供 2 个核心端点(完整路径前缀 /api/v1/agent):
#   POST /api/v1/agent/run      运行 Agent 决策循环(只读自动查,写操作进待确认清单)
#   POST /api/v1/agent/execute  人工确认后真正执行被批准的写操作(二次验权落库)
# ============================================================

from typing import Any

from fastapi import APIRouter, HTTPException

from app.api.deps import CurrentUser, SessionDep
from app.core import agent, ai
from app.models import (
    AgentExecuteRequest,
    AgentExecuteResponse,
    AgentRunRequest,
    AgentRunResponse,
)

router = APIRouter(prefix="/agent", tags=["agent"])


# ── ① 运行 Agent(分析 + 工具调用轨迹 + 待确认方案) ───────────
@router.post("/run", response_model=AgentRunResponse)
def run_agent(
    *,
    session: SessionDep,
    current_user: CurrentUser,
    body: AgentRunRequest,
) -> Any:
    """
    Run the support-desk Agent (Scheme B: auto read tools, human confirmation for write tools).
    """
    try:
        return agent.run_ticket_agent(
            session=session,
            current_user=current_user,
            prompt=body.prompt,
            ticket_id=body.ticket_id,
            max_steps=body.max_steps,
        )
    except ai.AINotConfiguredError as exc:
        raise HTTPException(status_code=503, detail=str(exc))
    except ai.AIServiceError as exc:
        raise HTTPException(status_code=502, detail=str(exc))


# ── ② 人工确认后执行写操作(二次验权落库) ──────────────────────
@router.post("/execute", response_model=AgentExecuteResponse)
def execute_agent_actions(
    *,
    session: SessionDep,
    current_user: CurrentUser,
    body: AgentExecuteRequest,
) -> Any:
    """
    Execute human-approved write actions proposed by the Agent.
    """
    results = agent.execute_confirmed_actions(
        session=session,
        current_user=current_user,
        actions=body.actions,
    )
    return AgentExecuteResponse(results=results)
