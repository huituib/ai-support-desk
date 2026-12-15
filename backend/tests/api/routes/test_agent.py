import json
import uuid
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlmodel import Session, select

from app.core import ai
from app.core.config import settings
from app.models import Comment, Item, ItemPriority, ItemStatus
from tests.utils.item import create_random_item


def test_agent_run_multi_step_read_and_propose_writes(
    client: TestClient,
    superuser_token_headers: dict[str, str],
    db: Session,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """验证方案 B 完整多轮循环:只读自动查+脱敏、写操作拦截不改库、返回完整轨迹与待确认清单。"""
    create_resp = client.post(
        f"{settings.API_V1_STR}/items/",
        headers=superuser_token_headers,
        json={
            "title": "核心登录功能完全不可用",
            "description": "客户邮箱 tom@secret.com 手机号 13812345678 无法登录",
        },
    )
    assert create_resp.status_code == 200
    ticket_id = create_resp.json()["id"]

    client.post(
        f"{settings.API_V1_STR}/items/{ticket_id}/comments",
        headers=superuser_token_headers,
        json={"content": "全公司 50 人都被拦截在登录页"},
    )

    captured_tool_messages: list[str] = []
    call_count = 0

    def _fake_chat_with_tools(
        messages: list[dict[str, Any]], **_kwargs: Any
    ) -> dict[str, Any]:
        nonlocal call_count
        call_count += 1
        for msg in messages:
            if msg.get("role") == "tool":
                captured_tool_messages.append(str(msg.get("content", "")))

        if call_count == 1:
            # 第 1 轮:并发调两个只读工具
            return {
                "role": "assistant",
                "content": None,
                "tool_calls": [
                    {
                        "id": "call_read_1",
                        "type": "function",
                        "function": {
                            "name": "get_ticket",
                            "arguments": json.dumps({"ticket_id": ticket_id}),
                        },
                    },
                    {
                        "id": "call_read_2",
                        "type": "function",
                        "function": {
                            "name": "list_comments",
                            "arguments": json.dumps({"ticket_id": ticket_id}),
                        },
                    },
                ],
            }
        if call_count == 2:
            # 第 2 轮:发起两个写工具(应被方案 B 拦截进 pending_actions,绝不直接改库)
            return {
                "role": "assistant",
                "content": None,
                "tool_calls": [
                    {
                        "id": "call_write_1",
                        "type": "function",
                        "function": {
                            "name": "update_priority",
                            "arguments": json.dumps(
                                {"ticket_id": ticket_id, "priority": "urgent"}
                            ),
                        },
                    },
                    {
                        "id": "call_write_2",
                        "type": "function",
                        "function": {
                            "name": "add_comment",
                            "arguments": json.dumps(
                                {
                                    "ticket_id": ticket_id,
                                    "content": "已升级为紧急工单，工程师正在排查登录故障。",
                                }
                            ),
                        },
                    },
                ],
            }
        # 第 3 轮:给出最终总结
        return {
            "role": "assistant",
            "content": "该工单影响全公司登录，建议升级为 urgent 并立即回复客户。",
        }

    monkeypatch.setattr(ai, "chat_completion_raw", _fake_chat_with_tools)

    resp = client.post(
        f"{settings.API_V1_STR}/agent/run",
        headers=superuser_token_headers,
        json={"prompt": "分析这张工单并给出处理方案", "ticket_id": ticket_id},
    )
    assert resp.status_code == 200
    data = resp.json()

    assert data["reached_max_steps"] is False
    assert "urgent" in data["summary"]
    assert len(data["steps"]) == 4
    assert [s["tool"] for s in data["steps"]] == [
        "get_ticket",
        "list_comments",
        "update_priority",
        "add_comment",
    ]
    assert [s["status"] for s in data["steps"]] == [
        "ok",
        "ok",
        "pending_confirmation",
        "pending_confirmation",
    ]
    assert len(data["pending_actions"]) == 2

    # 验证方案 B 护栏:人工确认前数据库绝对没被修改!
    db.expire_all()
    db_item = db.get(Item, uuid.UUID(ticket_id))
    assert db_item is not None
    assert db_item.priority == ItemPriority.MEDIUM
    db_comments = db.exec(select(Comment).where(Comment.item_id == db_item.id)).all()
    assert len(db_comments) == 1

    # 验证隐私防线:工具返回给大模型的内容不含真实邮箱与手机号
    joined_tool_outputs = "\n".join(captured_tool_messages)
    assert "tom@secret.com" not in joined_tool_outputs
    assert "13812345678" not in joined_tool_outputs
    assert settings.FIRST_SUPERUSER not in joined_tool_outputs
    assert "[EMAIL]" in joined_tool_outputs
    assert "[PHONE]" in joined_tool_outputs
    assert "客户" in joined_tool_outputs


def test_agent_execute_confirmed_actions_updates_db(
    client: TestClient, superuser_token_headers: dict[str, str], db: Session
) -> None:
    """验证人工确认后调用 /agent/execute 真正落库更新优先级、状态与评论。"""
    item = create_random_item(db)
    ticket_id = str(item.id)

    resp = client.post(
        f"{settings.API_V1_STR}/agent/execute",
        headers=superuser_token_headers,
        json={
            "actions": [
                {
                    "tool": "update_priority",
                    "arguments": {"ticket_id": ticket_id, "priority": "urgent"},
                    "summary": "升级为 urgent",
                },
                {
                    "tool": "update_status",
                    "arguments": {"ticket_id": ticket_id, "status": "in_progress"},
                    "summary": "状态改为处理中",
                },
                {
                    "tool": "add_comment",
                    "arguments": {
                        "ticket_id": ticket_id,
                        "content": "人工确认发送的回复",
                    },
                    "summary": "发送回复",
                },
            ]
        },
    )
    assert resp.status_code == 200
    results = resp.json()["results"]
    assert len(results) == 3
    assert all(r["success"] for r in results)

    db.expire_all()
    refreshed = db.get(Item, item.id)
    assert refreshed is not None
    assert refreshed.priority == ItemPriority.URGENT
    assert refreshed.status == ItemStatus.IN_PROGRESS
    comments = db.exec(select(Comment).where(Comment.item_id == item.id)).all()
    assert len(comments) == 1
    assert comments[0].content == "人工确认发送的回复"


def test_agent_execute_blocks_unauthorized_ticket(
    client: TestClient, normal_user_token_headers: dict[str, str], db: Session
) -> None:
    """验证普通用户无法通过 /agent/execute 越权修改别人的工单。"""
    other_item = create_random_item(db)
    resp = client.post(
        f"{settings.API_V1_STR}/agent/execute",
        headers=normal_user_token_headers,
        json={
            "actions": [
                {
                    "tool": "update_priority",
                    "arguments": {"ticket_id": str(other_item.id), "priority": "urgent"},
                    "summary": "试图越权修改",
                }
            ]
        },
    )
    assert resp.status_code == 200
    result = resp.json()["results"][0]
    assert result["success"] is False
    assert "Not enough permissions" in result["detail"]

    db.expire_all()
    refreshed = db.get(Item, other_item.id)
    assert refreshed is not None
    assert refreshed.priority == ItemPriority.MEDIUM


def test_agent_max_steps_guardrail(
    client: TestClient,
    superuser_token_headers: dict[str, str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """验证模型陷入死循环不断调用工具时,达到 max_steps 会立刻安全终止。"""

    def _infinite_tool_loop(
        _messages: list[dict[str, Any]], **_kwargs: Any
    ) -> dict[str, Any]:
        return {
            "role": "assistant",
            "content": None,
            "tool_calls": [
                {
                    "id": "call_loop",
                    "type": "function",
                    "function": {"name": "list_tickets", "arguments": "{}"},
                }
            ],
        }

    monkeypatch.setattr(ai, "chat_completion_raw", _infinite_tool_loop)
    resp = client.post(
        f"{settings.API_V1_STR}/agent/run",
        headers=superuser_token_headers,
        json={"prompt": "帮我看看待办工单", "max_steps": 2},
    )
    assert resp.status_code == 200
    data = resp.json()
    assert data["reached_max_steps"] is True
    assert len(data["steps"]) == 2


def test_agent_run_error_handling_503_and_502(
    client: TestClient,
    superuser_token_headers: dict[str, str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """验证未配置 Key 返回 503、上游异常返回 502。"""
    monkeypatch.setattr(settings, "AI_API_KEY", None)
    resp_503 = client.post(
        f"{settings.API_V1_STR}/agent/run",
        headers=superuser_token_headers,
        json={"prompt": "查工单"},
    )
    assert resp_503.status_code == 503

    def _raise_502(*_args: Any, **_kwargs: Any) -> dict[str, Any]:
        raise ai.AIServiceError("AI upstream returned HTTP 500.")

    monkeypatch.setattr(ai, "chat_completion_raw", _raise_502)
    resp_502 = client.post(
        f"{settings.API_V1_STR}/agent/run",
        headers=superuser_token_headers,
        json={"prompt": "查工单"},
    )
    assert resp_502.status_code == 502
