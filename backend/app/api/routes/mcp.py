# ============================================================
# api/routes/mcp.py —— MCP Streamable HTTP 服务端点
# ------------------------------------------------------------
# 挂载标准 MCP JSON-RPC 2.0 端点:
#   POST /api/v1/mcp
#
# 安全与协议特性:
#   1. 强制要求 Bearer JWT 登录态(CurrentUser),所有工具与资源自动按用户权限隔离;
#   2. 支持 MCP 2025-03-26 Streamable HTTP 规范:
#      * 普通请求(含 id)返回 200 JSON-RPC 响应 + MCP-Protocol-Version 响应头
#      * 通知消息(无 id,如 notifications/initialized)返回 202 Accepted
# ============================================================

from typing import Any

from fastapi import APIRouter, Response
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict

from app.api.deps import CurrentUser, SessionDep
from app.core.mcp_server import MCP_PROTOCOL_VERSION, handle_mcp_request

router = APIRouter(prefix="/mcp", tags=["mcp"])


class MCPJsonRpcRequest(BaseModel):
    """标准 MCP JSON-RPC 2.0 请求体(同时兼容 Swagger 调试与外部 MCP Client)。"""

    model_config = ConfigDict(
        json_schema_extra={
            "example": {
                "jsonrpc": "2.0",
                "id": 1,
                "method": "tools/list",
                "params": {},
            }
        }
    )

    jsonrpc: str = "2.0"
    id: int | str | None = None
    method: str
    params: dict[str, Any] | None = None


@router.post("", response_model=None)
def mcp_endpoint(
    *,
    session: SessionDep,
    current_user: CurrentUser,
    body: MCPJsonRpcRequest,
) -> Response:
    """
    Standard MCP (Model Context Protocol) Streamable HTTP endpoint (JSON-RPC 2.0).

    Supported methods:
    - `initialize`: protocol handshake and capability discovery
    - `notifications/initialized`: client ready notification (returns 202)
    - `ping`: health ping
    - `tools/list`: dynamically discover all 6 support-desk tools and JSON schemas
    - `tools/call`: invoke a tool scoped to the authenticated user (write tools require `confirm=true`)
    - `resources/list` & `resources/read`: read live ticket summary resource (`tickets://summary`)
    """
    payload = body.model_dump(exclude_none=True)
    result = handle_mcp_request(
        session=session,
        current_user=current_user,
        payload=payload,
    )
    headers = {"MCP-Protocol-Version": MCP_PROTOCOL_VERSION}
    if result is None:
        return Response(status_code=202, headers=headers)
    return JSONResponse(content=result, headers=headers)
