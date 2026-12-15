import json
from typing import Any

from fastapi.testclient import TestClient
from sqlmodel import Session, select

from app.core.config import settings
from app.core.mcp_server import (
    JSONRPC_METHOD_NOT_FOUND,
    MCP_PROTOCOL_VERSION,
    SUMMARY_RESOURCE_URI,
)
from app.models import Comment, Item, ItemPriority
from tests.utils.item import create_random_item


def _mcp_post(
    client: TestClient,
    headers: dict[str, str],
    method: str,
    params: dict[str, Any] | None = None,
    req_id: int | str | None = 1,
) -> Any:
    body: dict[str, Any] = {"jsonrpc": "2.0", "method": method}
    if req_id is not None:
        body["id"] = req_id
    if params is not None:
        body["params"] = params
    return client.post(f"{settings.API_V1_STR}/mcp", headers=headers, json=body)


def test_mcp_initialize_ping_and_notification(
    client: TestClient, superuser_token_headers: dict[str, str]
) -> None:
    """验证 MCP 标准握手、保活 ping 与无 id 通知(202 Accepted)。"""
    init_resp = _mcp_post(
        client,
        superuser_token_headers,
        "initialize",
        params={"protocolVersion": MCP_PROTOCOL_VERSION},
        req_id=1,
    )
    assert init_resp.status_code == 200
    assert init_resp.headers.get("MCP-Protocol-Version") == MCP_PROTOCOL_VERSION
    init_body = init_resp.json()
    assert init_body["jsonrpc"] == "2.0"
    assert init_body["id"] == 1
    assert init_body["result"]["protocolVersion"] == MCP_PROTOCOL_VERSION
    assert init_body["result"]["serverInfo"]["name"] == "ai-support-desk-mcp"
    assert "tools" in init_body["result"]["capabilities"]
    assert "resources" in init_body["result"]["capabilities"]

    # notifications/initialized 不带 id,按 Streamable HTTP 规范返回 202
    notif_resp = _mcp_post(
        client,
        superuser_token_headers,
        "notifications/initialized",
        req_id=None,
    )
    assert notif_resp.status_code == 202

    ping_resp = _mcp_post(client, superuser_token_headers, "ping", req_id=2)
    assert ping_resp.status_code == 200
    assert ping_resp.json()["result"] == {}


def test_mcp_tools_list_discovers_all_six_tools(
    client: TestClient, superuser_token_headers: dict[str, str]
) -> None:
    """验证 tools/list 动态暴露全部 6 个工单工具,且写工具带有 confirm 安全锁参数。"""
    resp = _mcp_post(client, superuser_token_headers, "tools/list", req_id=10)
    assert resp.status_code == 200
    tools = resp.json()["result"]["tools"]
    by_name = {tool["name"]: tool for tool in tools}

    assert set(by_name.keys()) == {
        "get_ticket",
        "list_comments",
        "list_tickets",
        "update_priority",
        "update_status",
        "add_comment",
    }

    for read_name in ("get_ticket", "list_comments", "list_tickets"):
        assert by_name[read_name]["annotations"]["readOnlyHint"] is True
        assert "confirm" not in by_name[read_name]["inputSchema"]["properties"]

    for write_name in ("update_priority", "update_status", "add_comment"):
        assert by_name[write_name]["annotations"]["readOnlyHint"] is False
        assert "confirm" in by_name[write_name]["inputSchema"]["properties"]


def test_mcp_read_tools_and_pii_redaction(
    client: TestClient, superuser_token_headers: dict[str, str]
) -> None:
    """验证通过 MCP tools/call 读取工单与评论时,自动完成 PII 脱敏与角色匿名化。"""
    create_resp = client.post(
        f"{settings.API_V1_STR}/items/",
        headers=superuser_token_headers,
        json={
            "title": "无法导出报表",
            "description": "联系邮箱 alice@private.com 电话 13900001111",
        },
    )
    assert create_resp.status_code == 200
    ticket_id = create_resp.json()["id"]

    client.post(
        f"{settings.API_V1_STR}/items/{ticket_id}/comments",
        headers=superuser_token_headers,
        json={"content": "我的 API key 是 sk-1234567890abcdef123456"},
    )

    get_resp = _mcp_post(
        client,
        superuser_token_headers,
        "tools/call",
        params={"name": "get_ticket", "arguments": {"ticket_id": ticket_id}},
    )
    assert get_resp.status_code == 200
    tool_res = get_resp.json()["result"]
    assert tool_res["isError"] is False
    ticket_data = json.loads(tool_res["content"][0]["text"])
    assert ticket_data["id"] == ticket_id
    assert "alice@private.com" not in ticket_data["description"]
    assert "13900001111" not in ticket_data["description"]
    assert "[EMAIL]" in ticket_data["description"]
    assert "[PHONE]" in ticket_data["description"]

    comments_resp = _mcp_post(
        client,
        superuser_token_headers,
        "tools/call",
        params={"name": "list_comments", "arguments": {"ticket_id": ticket_id}},
    )
    comments_data = json.loads(comments_resp.json()["result"]["content"][0]["text"])
    assert comments_data["count"] == 1
    assert comments_data["comments"][0]["role"] == "客户"
    assert "sk-1234567890abcdef123456" not in comments_data["comments"][0]["content"]
    assert "[SECRET]" in comments_data["comments"][0]["content"]


def test_mcp_write_tools_require_confirm_then_update_db(
    client: TestClient, superuser_token_headers: dict[str, str], db: Session
) -> None:
    """验证 MCP 写工具默认 confirm=false 只预检不改库,传 confirm=true 才真正落库。"""
    item = create_random_item(db)
    ticket_id = str(item.id)

    # 1. 不传 confirm(默认 false) -> 返回 confirmation_required,数据库不变
    dry_resp = _mcp_post(
        client,
        superuser_token_headers,
        "tools/call",
        params={
            "name": "update_priority",
            "arguments": {"ticket_id": ticket_id, "priority": "urgent"},
        },
    )
    assert dry_resp.status_code == 200
    dry_result = dry_resp.json()["result"]
    assert dry_result["isError"] is False
    dry_payload = json.loads(dry_result["content"][0]["text"])
    assert dry_payload["status"] == "confirmation_required"

    db.expire_all()
    unchanged = db.get(Item, item.id)
    assert unchanged is not None
    assert unchanged.priority == ItemPriority.MEDIUM

    # 2. 显式传 confirm=true -> 真正落库更新
    exec_resp = _mcp_post(
        client,
        superuser_token_headers,
        "tools/call",
        params={
            "name": "update_priority",
            "arguments": {"ticket_id": ticket_id, "priority": "urgent", "confirm": True},
        },
    )
    exec_payload = json.loads(exec_resp.json()["result"]["content"][0]["text"])
    assert exec_payload["status"] == "executed"

    db.expire_all()
    updated = db.get(Item, item.id)
    assert updated is not None
    assert updated.priority == ItemPriority.URGENT

    # 3. 验证 add_comment 同样遵循 confirm=true 才落库
    comment_resp = _mcp_post(
        client,
        superuser_token_headers,
        "tools/call",
        params={
            "name": "add_comment",
            "arguments": {
                "ticket_id": ticket_id,
                "content": "通过 MCP 确认发送的客服回复",
                "confirm": True,
            },
        },
    )
    comment_payload = json.loads(comment_resp.json()["result"]["content"][0]["text"])
    assert comment_payload["status"] == "executed"
    db_comments = db.exec(select(Comment).where(Comment.item_id == item.id)).all()
    assert len(db_comments) == 1
    assert db_comments[0].content == "通过 MCP 确认发送的客服回复"


def test_mcp_enforces_auth_and_user_permissions(
    client: TestClient, normal_user_token_headers: dict[str, str], db: Session
) -> None:
    """验证未登录返 401;普通用户无法通过 MCP 越权查看或修改别人的工单。"""
    unauth_resp = client.post(
        f"{settings.API_V1_STR}/mcp",
        json={"jsonrpc": "2.0", "id": 1, "method": "tools/list"},
    )
    assert unauth_resp.status_code == 401

    other_item = create_random_item(db)
    read_resp = _mcp_post(
        client,
        normal_user_token_headers,
        "tools/call",
        params={"name": "get_ticket", "arguments": {"ticket_id": str(other_item.id)}},
    )
    assert read_resp.status_code == 200
    read_result = read_resp.json()["result"]
    assert read_result["isError"] is True
    assert "Not enough permissions" in read_result["content"][0]["text"]

    write_resp = _mcp_post(
        client,
        normal_user_token_headers,
        "tools/call",
        params={
            "name": "update_priority",
            "arguments": {
                "ticket_id": str(other_item.id),
                "priority": "urgent",
                "confirm": True,
            },
        },
    )
    write_result = write_resp.json()["result"]
    assert write_result["isError"] is True
    assert "Not enough permissions" in write_result["content"][0]["text"]

    db.expire_all()
    refreshed = db.get(Item, other_item.id)
    assert refreshed is not None
    assert refreshed.priority == ItemPriority.MEDIUM


def test_mcp_resources_and_jsonrpc_errors(
    client: TestClient, superuser_token_headers: dict[str, str], db: Session
) -> None:
    """验证 resources/list、resources/read 及未知方法/工具的标准 JSON-RPC 错误码。"""
    create_random_item(db)

    list_resp = _mcp_post(client, superuser_token_headers, "resources/list")
    resources = list_resp.json()["result"]["resources"]
    assert any(r["uri"] == SUMMARY_RESOURCE_URI for r in resources)

    read_resp = _mcp_post(
        client,
        superuser_token_headers,
        "resources/read",
        params={"uri": SUMMARY_RESOURCE_URI},
    )
    summary = json.loads(read_resp.json()["result"]["contents"][0]["text"])
    assert summary["scope"] == "all_tickets"
    assert summary["total"] >= 1

    unknown_method_resp = _mcp_post(
        client, superuser_token_headers, "nonexistent/method", req_id=99
    )
    assert unknown_method_resp.status_code == 200
    err = unknown_method_resp.json()["error"]
    assert err["code"] == JSONRPC_METHOD_NOT_FOUND
    assert unknown_method_resp.json()["id"] == 99
