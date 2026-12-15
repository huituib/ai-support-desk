# ============================================================
# core/mcp_server.py —— 标准 MCP (Model Context Protocol) 协议分发层
# ------------------------------------------------------------
# 遵循 MCP 2025-03-26 Streamable HTTP (JSON-RPC 2.0) 核心规范:
#   * initialize / notifications/initialized / ping  协议握手与保活
#   * tools/list / tools/call                        动态工具发现与标准调用
#   * resources/list / resources/read                只读工单统计资源暴露
#
# 架构复用的精髓:
#   1. 工具实现 100% 复用 core/ticket_tools.py(与 Iter 6 Agent 同一套代码);
#   2. 权限隔离 100% 复用 FastAPI CurrentUser(每个 MCP 请求都绑定真实登录用户);
#   3. 写操作安全延续方案 B:写工具默认 confirm=false(只预检返回摘要不改库),
#      必须显式传 confirm=true 才会真正提交 PostgreSQL。
# ============================================================

import copy
import json
from typing import Any

from sqlmodel import Session, select

from app.core.ticket_tools import (
    AGENT_TOOL_SCHEMAS,
    READ_TOOLS,
    WRITE_TOOLS,
    ToolExecutionError,
    validate_and_summarize_write_action,
)
from app.models import Item, User

MCP_PROTOCOL_VERSION = "2025-03-26"
MCP_SERVER_INFO: dict[str, str] = {
    "name": "ai-support-desk-mcp",
    "version": "1.0.0",
}
MCP_SERVER_INSTRUCTIONS = (
    "这是智能工单系统（ai-support-desk）的 MCP 服务。"
    "只读工具（get_ticket / list_comments / list_tickets）会自动做 PII 脱敏并按当前用户权限过滤；"
    "写工具（update_priority / update_status / add_comment）默认 confirm=false 仅返回变更预检摘要，"
    "请在用户确认后传 confirm=true 才真正写入数据库。"
)

# 标准 JSON-RPC 2.0 错误码
JSONRPC_INVALID_REQUEST = -32600
JSONRPC_METHOD_NOT_FOUND = -32601
JSONRPC_INVALID_PARAMS = -32602
JSONRPC_INTERNAL_ERROR = -32603

SUMMARY_RESOURCE_URI = "tickets://summary"


def _jsonrpc_result(req_id: int | str, result: dict[str, Any]) -> dict[str, Any]:
    return {"jsonrpc": "2.0", "id": req_id, "result": result}


def _jsonrpc_error(
    req_id: int | str | None,
    code: int,
    message: str,
    data: Any = None,
) -> dict[str, Any]:
    error_obj: dict[str, Any] = {"code": code, "message": message}
    if data is not None:
        error_obj["data"] = data
    return {"jsonrpc": "2.0", "id": req_id, "error": error_obj}


def _tool_text_result(payload: dict[str, Any], *, is_error: bool = False) -> dict[str, Any]:
    """按 MCP 规范构造 tools/call 返回结构(content 列表 + isError 标记)。"""
    return {
        "content": [
            {
                "type": "text",
                "text": json.dumps(payload, ensure_ascii=False),
            }
        ],
        "isError": is_error,
    }


def get_mcp_tools() -> list[dict[str, Any]]:
    """从 AGENT_TOOL_SCHEMAS 动态生成 MCP tools/list 清单(单一事实来源,避免重复维护)。"""
    mcp_tools: list[dict[str, Any]] = []
    for schema in AGENT_TOOL_SCHEMAS:
        fn = schema["function"]
        name: str = fn["name"]
        is_write = name in WRITE_TOOLS
        input_schema: dict[str, Any] = copy.deepcopy(fn["parameters"])

        if is_write:
            # 为所有写工具注入安全确认开关 confirm(默认 false 仅预检,true 才落库)
            properties = input_schema.setdefault("properties", {})
            properties["confirm"] = {
                "type": "boolean",
                "default": False,
                "description": (
                    "写操作二次确认开关：默认 false 仅返回变更预检摘要不改库；"
                    "经人工确认后传 true 才会真正写入数据库。"
                ),
            }

        mcp_tools.append(
            {
                "name": name,
                "description": fn["description"],
                "inputSchema": input_schema,
                "annotations": {
                    "readOnlyHint": not is_write,
                    "destructiveHint": False,
                    "idempotentHint": name in {"get_ticket", "list_comments", "list_tickets", "update_priority", "update_status"},
                    "openWorldHint": False,
                },
            }
        )
    return mcp_tools


def get_mcp_resources() -> list[dict[str, Any]]:
    """声明 MCP 暴露的只读资源清单(resources/list)。"""
    return [
        {
            "uri": SUMMARY_RESOURCE_URI,
            "name": "Support Desk Ticket Summary",
            "description": "当前用户有权查看的工单按状态与优先级统计概览（实时查询、不含敏感信息）。",
            "mimeType": "application/json",
        }
    ]


def _read_summary_resource(session: Session, current_user: User) -> dict[str, Any]:
    """按当前用户权限实时统计工单状态与优先级分布。"""
    statement = select(Item)
    if not current_user.is_superuser:
        statement = statement.where(Item.owner_id == current_user.id)
    items = session.exec(statement).all()

    by_status: dict[str, int] = {}
    by_priority: dict[str, int] = {}
    for item in items:
        st = str(item.status)
        pr = str(item.priority)
        by_status[st] = by_status.get(st, 0) + 1
        by_priority[pr] = by_priority.get(pr, 0) + 1

    return {
        "scope": "all_tickets" if current_user.is_superuser else "own_tickets",
        "total": len(items),
        "by_status": by_status,
        "by_priority": by_priority,
    }


def _handle_tools_call(
    *,
    session: Session,
    current_user: User,
    req_id: int | str,
    params: dict[str, Any],
) -> dict[str, Any]:
    tool_name = params.get("name")
    raw_arguments = params.get("arguments")
    if not isinstance(tool_name, str) or not tool_name.strip():
        return _jsonrpc_error(
            req_id, JSONRPC_INVALID_PARAMS, "Missing required string parameter: name"
        )
    if raw_arguments is None:
        arguments: dict[str, Any] = {}
    elif isinstance(raw_arguments, dict):
        arguments = dict(raw_arguments)
    else:
        return _jsonrpc_error(
            req_id, JSONRPC_INVALID_PARAMS, "Parameter 'arguments' must be a JSON object."
        )

    # 1. 只读工具:直接执行(内部强绑 current_user 权限 + redact_pii 脱敏)
    if tool_name in READ_TOOLS:
        tool_fn = READ_TOOLS[tool_name]
        try:
            result = tool_fn(session=session, current_user=current_user, **arguments)
            return _jsonrpc_result(req_id, _tool_text_result(result, is_error=False))
        except (ToolExecutionError, TypeError) as exc:
            return _jsonrpc_result(
                req_id, _tool_text_result({"error": str(exc)}, is_error=True)
            )

    # 2. 写工具:延续方案 B 安全锁(confirm=False 预检拦截,confirm=True 才写库)
    if tool_name in WRITE_TOOLS:
        raw_confirm = arguments.pop("confirm", False)
        if not isinstance(raw_confirm, bool):
            return _jsonrpc_result(
                req_id,
                _tool_text_result(
                    {"error": "Parameter 'confirm' must be a boolean (true/false)."},
                    is_error=True,
                ),
            )
        try:
            normalized_args, summary = validate_and_summarize_write_action(
                session=session,
                current_user=current_user,
                tool_name=tool_name,
                arguments=arguments,
            )
            if not raw_confirm:
                return _jsonrpc_result(
                    req_id,
                    _tool_text_result(
                        {
                            "status": "confirmation_required",
                            "tool": tool_name,
                            "arguments": normalized_args,
                            "summary": summary,
                            "message": (
                                "该写操作尚未写入数据库。请向用户确认后，"
                                "重新调用本工具并传 confirm=true 以正式执行。"
                            ),
                        },
                        is_error=False,
                    ),
                )

            write_fn = WRITE_TOOLS[tool_name]
            write_result = write_fn(
                session=session, current_user=current_user, **normalized_args
            )
            return _jsonrpc_result(
                req_id,
                _tool_text_result(
                    {
                        "status": "executed",
                        "summary": summary,
                        "result": write_result,
                    },
                    is_error=False,
                ),
            )
        except (ToolExecutionError, TypeError) as exc:
            return _jsonrpc_result(
                req_id, _tool_text_result({"error": str(exc)}, is_error=True)
            )

    # 3. 未知工具名 -> 标准 JSON-RPC Invalid params
    return _jsonrpc_error(req_id, JSONRPC_INVALID_PARAMS, f"Unknown tool: {tool_name}")


def handle_mcp_request(
    *,
    session: Session,
    current_user: User,
    payload: dict[str, Any],
) -> dict[str, Any] | None:
    """统一分发一条 MCP JSON-RPC 2.0 请求。

    若为 Notification(不含 id 字段,如 notifications/initialized),返回 None,
    由 HTTP 层响应 202 Accepted。
    """
    req_id = payload.get("id")
    jsonrpc = payload.get("jsonrpc")
    method = payload.get("method")
    params = payload.get("params") or {}

    if jsonrpc != "2.0" or not isinstance(method, str) or not method.strip():
        return _jsonrpc_error(
            req_id if isinstance(req_id, (int, str)) else None,
            JSONRPC_INVALID_REQUEST,
            "Invalid JSON-RPC 2.0 request: 'jsonrpc' must be '2.0' and 'method' must be a string.",
        )

    if not isinstance(params, dict):
        return _jsonrpc_error(
            req_id if isinstance(req_id, (int, str)) else None,
            JSONRPC_INVALID_PARAMS,
            "JSON-RPC 'params' must be an object when provided.",
        )

    # JSON-RPC Notification(无 id,客户端不期望响应体)
    if req_id is None:
        return None

    if not isinstance(req_id, (int, str)):
        return _jsonrpc_error(
            None, JSONRPC_INVALID_REQUEST, "JSON-RPC 'id' must be a string or integer."
        )

    # ── MCP 核心方法路由 ───────────────────────────────────────
    if method == "initialize":
        return _jsonrpc_result(
            req_id,
            {
                "protocolVersion": MCP_PROTOCOL_VERSION,
                "capabilities": {
                    "tools": {"listChanged": False},
                    "resources": {"subscribe": False, "listChanged": False},
                },
                "serverInfo": MCP_SERVER_INFO,
                "instructions": MCP_SERVER_INSTRUCTIONS,
            },
        )

    if method == "ping":
        return _jsonrpc_result(req_id, {})

    if method == "tools/list":
        return _jsonrpc_result(req_id, {"tools": get_mcp_tools()})

    if method == "tools/call":
        return _handle_tools_call(
            session=session,
            current_user=current_user,
            req_id=req_id,
            params=params,
        )

    if method == "resources/list":
        return _jsonrpc_result(req_id, {"resources": get_mcp_resources()})

    if method == "resources/read":
        uri = params.get("uri")
        if not isinstance(uri, str) or not uri.strip():
            return _jsonrpc_error(
                req_id, JSONRPC_INVALID_PARAMS, "Missing required string parameter: uri"
            )
        if uri == SUMMARY_RESOURCE_URI:
            summary_data = _read_summary_resource(session, current_user)
            return _jsonrpc_result(
                req_id,
                {
                    "contents": [
                        {
                            "uri": SUMMARY_RESOURCE_URI,
                            "mimeType": "application/json",
                            "text": json.dumps(summary_data, ensure_ascii=False),
                        }
                    ]
                },
            )
        return _jsonrpc_error(req_id, JSONRPC_INVALID_PARAMS, f"Resource not found: {uri}")

    return _jsonrpc_error(req_id, JSONRPC_METHOD_NOT_FOUND, f"Method not found: {method}")
