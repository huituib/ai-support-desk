# ============================================================
# core/ticket_tools.py —— 工单系统 6 个标准工具(Agent 与 MCP 共用)
# ------------------------------------------------------------
# 读写分离设计:
#   只读工具(Agent 决策循环内自动执行,返回值统一经 redact_pii 脱敏):
#     1. get_ticket      查询单张工单详情
#     2. list_comments   查询工单历史评论(角色匿名化为 客户/客服)
#     3. list_tickets    按 status / priority 查询有权访问的工单列表
#   写工具(方案 B 下循环内拦截进待确认清单,人工确认后再真正执行):
#     4. update_priority 修改工单优先级
#     5. update_status   修改工单状态
#     6. add_comment     向工单添加一条客服回复
# 安全铁律:所有工具均强绑 current_user 校验归属权,绝不信任大模型传入的越权 ID。
# ============================================================

import uuid
from collections.abc import Callable
from typing import Any

from sqlmodel import Session, col, select

from app.core.ai import redact_pii
from app.models import Comment, Item, ItemPriority, ItemStatus, User


class ToolExecutionError(ValueError):
    """工具参数非法、目标工单不存在或无权限访问时抛出。"""


def _parse_uuid(raw_id: Any) -> uuid.UUID:
    if not isinstance(raw_id, str) or not raw_id.strip():
        raise ToolExecutionError("ticket_id must be a non-empty UUID string.")
    try:
        return uuid.UUID(raw_id.strip())
    except ValueError as exc:
        raise ToolExecutionError(f"Invalid ticket_id UUID: {raw_id!r}") from exc


def _get_authorized_item(
    session: Session, current_user: User, ticket_id: Any
) -> Item:
    item_uuid = _parse_uuid(ticket_id)
    item = session.get(Item, item_uuid)
    if not item:
        raise ToolExecutionError(f"Ticket not found: {item_uuid}")
    if not current_user.is_superuser and item.owner_id != current_user.id:
        raise ToolExecutionError("Not enough permissions to access this ticket.")
    return item


# ── 3 个只读工具 ──────────────────────────────────────────────


def tool_get_ticket(
    session: Session, current_user: User, *, ticket_id: str
) -> dict[str, Any]:
    """查询单张工单详情(返回给大模型前自动做 PII 脱敏)。"""
    item = _get_authorized_item(session, current_user, ticket_id)
    return {
        "id": str(item.id),
        "title": redact_pii(item.title),
        "description": redact_pii(item.description) if item.description else "",
        "status": str(item.status),
        "priority": str(item.priority),
        "created_at": item.created_at.isoformat() if item.created_at else None,
    }


def tool_list_comments(
    session: Session, current_user: User, *, ticket_id: str
) -> dict[str, Any]:
    """查询某工单下的全部历史评论(角色匿名化 + PII 脱敏,按时间正序)。"""
    item = _get_authorized_item(session, current_user, ticket_id)
    statement = (
        select(Comment)
        .where(Comment.item_id == item.id)
        .order_by(col(Comment.created_at).asc())
    )
    comments = session.exec(statement).all()
    return {
        "ticket_id": str(item.id),
        "count": len(comments),
        "comments": [
            {
                "id": str(c.id),
                "role": "客户" if c.author_id == item.owner_id else "客服",
                "content": redact_pii(c.content),
                "created_at": c.created_at.isoformat() if c.created_at else None,
            }
            for c in comments
        ],
    }


def tool_list_tickets(
    session: Session,
    current_user: User,
    *,
    status: str | None = None,
    priority: str | None = None,
    limit: int = 10,
) -> dict[str, Any]:
    """按可选状态与优先级查询当前用户有权访问的工单列表。"""
    statement = select(Item)
    if not current_user.is_superuser:
        statement = statement.where(Item.owner_id == current_user.id)

    if status is not None and status != "":
        try:
            parsed_status = ItemStatus(status.strip().lower())
        except ValueError as exc:
            raise ToolExecutionError(f"Invalid status: {status!r}") from exc
        statement = statement.where(Item.status == parsed_status)

    if priority is not None and priority != "":
        try:
            parsed_priority = ItemPriority(priority.strip().lower())
        except ValueError as exc:
            raise ToolExecutionError(f"Invalid priority: {priority!r}") from exc
        statement = statement.where(Item.priority == parsed_priority)

    safe_limit = max(1, min(int(limit), 50))
    statement = statement.order_by(col(Item.created_at).desc()).limit(safe_limit)
    items = session.exec(statement).all()

    return {
        "count": len(items),
        "tickets": [
            {
                "id": str(i.id),
                "title": redact_pii(i.title),
                "description": redact_pii(i.description) if i.description else "",
                "status": str(i.status),
                "priority": str(i.priority),
                "created_at": i.created_at.isoformat() if i.created_at else None,
            }
            for i in items
        ],
    }


# ── 3 个写工具(方案 B 下必须人工确认后才真正执行) ────────────────


def tool_update_priority(
    session: Session, current_user: User, *, ticket_id: str, priority: str
) -> dict[str, Any]:
    """修改工单优先级并提交数据库。"""
    item = _get_authorized_item(session, current_user, ticket_id)
    try:
        parsed_priority = ItemPriority(priority.strip().lower())
    except ValueError as exc:
        raise ToolExecutionError(f"Invalid priority: {priority!r}") from exc

    old_priority = str(item.priority)
    item.priority = parsed_priority
    session.add(item)
    session.commit()
    session.refresh(item)
    return {
        "ticket_id": str(item.id),
        "old_priority": old_priority,
        "new_priority": str(item.priority),
    }


def tool_update_status(
    session: Session, current_user: User, *, ticket_id: str, status: str
) -> dict[str, Any]:
    """修改工单状态并提交数据库。"""
    item = _get_authorized_item(session, current_user, ticket_id)
    try:
        parsed_status = ItemStatus(status.strip().lower())
    except ValueError as exc:
        raise ToolExecutionError(f"Invalid status: {status!r}") from exc

    old_status = str(item.status)
    item.status = parsed_status
    session.add(item)
    session.commit()
    session.refresh(item)
    return {
        "ticket_id": str(item.id),
        "old_status": old_status,
        "new_status": str(item.status),
    }


def tool_add_comment(
    session: Session, current_user: User, *, ticket_id: str, content: str
) -> dict[str, Any]:
    """向工单发表一条客服回复并提交数据库。"""
    item = _get_authorized_item(session, current_user, ticket_id)
    cleaned = content.strip() if isinstance(content, str) else ""
    if not cleaned or len(cleaned) > 2000:
        raise ToolExecutionError("Comment content must be between 1 and 2000 characters.")

    comment = Comment(content=cleaned, item_id=item.id, author_id=current_user.id)
    session.add(comment)
    session.commit()
    session.refresh(comment)
    return {
        "comment_id": str(comment.id),
        "ticket_id": str(item.id),
        "content": comment.content,
    }


def validate_and_summarize_write_action(
    session: Session,
    current_user: User,
    tool_name: str,
    arguments: dict[str, Any],
) -> tuple[dict[str, Any], str]:
    """方案 B 预检:在将写工具加入待确认清单前,先校验权限与参数并生成可读摘要。"""
    if tool_name not in WRITE_TOOLS:
        raise ToolExecutionError(f"Unsupported write tool: {tool_name!r}")

    item = _get_authorized_item(session, current_user, arguments.get("ticket_id"))
    ticket_id = str(item.id)
    safe_title = item.title[:40]

    if tool_name == "update_priority":
        raw_priority = arguments.get("priority")
        if not isinstance(raw_priority, str):
            raise ToolExecutionError("priority must be a string.")
        try:
            parsed = ItemPriority(raw_priority.strip().lower())
        except ValueError as exc:
            raise ToolExecutionError(f"Invalid priority: {raw_priority!r}") from exc
        normalized = {"ticket_id": ticket_id, "priority": str(parsed)}
        summary = f"将工单「{safe_title}」优先级从 {item.priority} 修改为 {parsed}"
        return normalized, summary

    if tool_name == "update_status":
        raw_status = arguments.get("status")
        if not isinstance(raw_status, str):
            raise ToolExecutionError("status must be a string.")
        try:
            parsed_st = ItemStatus(raw_status.strip().lower())
        except ValueError as exc:
            raise ToolExecutionError(f"Invalid status: {raw_status!r}") from exc
        normalized = {"ticket_id": ticket_id, "status": str(parsed_st)}
        summary = f"将工单「{safe_title}」状态从 {item.status} 修改为 {parsed_st}"
        return normalized, summary

    # add_comment
    raw_content = arguments.get("content")
    cleaned = raw_content.strip() if isinstance(raw_content, str) else ""
    if not cleaned or len(cleaned) > 2000:
        raise ToolExecutionError("Comment content must be between 1 and 2000 characters.")
    normalized = {"ticket_id": ticket_id, "content": cleaned}
    preview = cleaned if len(cleaned) <= 60 else f"{cleaned[:60]}..."
    summary = f"向工单「{safe_title}」发送回复：{preview}"
    return normalized, summary


# ── 工具注册表(字典查找分发) ──────────────────────────────────

ToolFn = Callable[..., dict[str, Any]]

READ_TOOLS: dict[str, ToolFn] = {
    "get_ticket": tool_get_ticket,
    "list_comments": tool_list_comments,
    "list_tickets": tool_list_tickets,
}

WRITE_TOOLS: dict[str, ToolFn] = {
    "update_priority": tool_update_priority,
    "update_status": tool_update_status,
    "add_comment": tool_add_comment,
}

# ── 发给大模型的 OpenAI Function Calling JSON Schema 菜单 ──────

AGENT_TOOL_SCHEMAS: list[dict[str, Any]] = [
    {
        "type": "function",
        "function": {
            "name": "get_ticket",
            "description": "根据工单 ID 查询单张工单的标题、描述、状态和优先级。",
            "parameters": {
                "type": "object",
                "properties": {
                    "ticket_id": {
                        "type": "string",
                        "description": "工单的 UUID 字符串",
                    }
                },
                "required": ["ticket_id"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "list_comments",
            "description": "查询指定工单下的全部历史对话评论（按时间正序）。",
            "parameters": {
                "type": "object",
                "properties": {
                    "ticket_id": {
                        "type": "string",
                        "description": "工单的 UUID 字符串",
                    }
                },
                "required": ["ticket_id"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "list_tickets",
            "description": "按可选状态和优先级查询工单列表（用于排查同类问题或汇总待办）。",
            "parameters": {
                "type": "object",
                "properties": {
                    "status": {
                        "type": "string",
                        "enum": ["open", "in_progress", "resolved", "closed"],
                        "description": "可选：按状态筛选",
                    },
                    "priority": {
                        "type": "string",
                        "enum": ["low", "medium", "high", "urgent"],
                        "description": "可选：按优先级筛选",
                    },
                    "limit": {
                        "type": "integer",
                        "description": "返回条数上限（1~50，默认 10）",
                        "default": 10,
                    },
                },
                "required": [],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "update_priority",
            "description": "提议修改指定工单的优先级（将进入人工确认清单）。",
            "parameters": {
                "type": "object",
                "properties": {
                    "ticket_id": {
                        "type": "string",
                        "description": "工单的 UUID 字符串",
                    },
                    "priority": {
                        "type": "string",
                        "enum": ["low", "medium", "high", "urgent"],
                        "description": "新的优先级",
                    },
                },
                "required": ["ticket_id", "priority"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "update_status",
            "description": "提议修改指定工单的状态（将进入人工确认清单）。",
            "parameters": {
                "type": "object",
                "properties": {
                    "ticket_id": {
                        "type": "string",
                        "description": "工单的 UUID 字符串",
                    },
                    "status": {
                        "type": "string",
                        "enum": ["open", "in_progress", "resolved", "closed"],
                        "description": "新的工单状态",
                    },
                },
                "required": ["ticket_id", "status"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "add_comment",
            "description": "提议向指定工单添加一条客服回复（将进入人工确认清单）。",
            "parameters": {
                "type": "object",
                "properties": {
                    "ticket_id": {
                        "type": "string",
                        "description": "工单的 UUID 字符串",
                    },
                    "content": {
                        "type": "string",
                        "description": "回复正文（1~2000 字符）",
                    },
                },
                "required": ["ticket_id", "content"],
            },
        },
    },
]
