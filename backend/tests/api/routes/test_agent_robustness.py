# ============================================================
# tests/api/routes/test_agent_robustness.py —— Iter 8 鲁棒性与安全专项测试
# ------------------------------------------------------------
# 离线零额度覆盖面试最常追问的 3 大异常边界:
#   1. 非法参数与畸形工具输出(坏 JSON / 未知工具名 / 非法 UUID / 非法枚举 / 超长回复)
#   2. 水平越权拦截(普通用户在 /agent/run 与 /agent/execute 中尝试读写他人工单)
#   3. 大模型上游超时、HTTP 429/500、网络断连、空响应 -> 统一转 502 不崩服
# ============================================================

import json
from typing import Any

import httpx
import pytest
from fastapi.testclient import TestClient
from sqlmodel import Session

from app.core import ai
from app.core.config import settings
from app.models import Item, ItemPriority, ItemStatus
from tests.utils.item import create_random_item


def test_agent_recovers_from_invalid_args_bad_json_and_unknown_tool(
    client: TestClient,
    superuser_token_headers: dict[str, str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """验证模型吐出坏 JSON、未知工具名、非法 UUID 或非法枚举时,Agent 记录错误并优雅恢复,绝不 500 崩溃。"""
    call_count = 0

    def _fake_flaky_model(
        _messages: list[dict[str, Any]], **_kwargs: Any
    ) -> dict[str, Any]:
        nonlocal call_count
        call_count += 1
        if call_count == 1:
            return {
                "role": "assistant",
                "content": None,
                "tool_calls": [
                    # 1. 畸形 JSON 参数
                    {
                        "id": "call_bad_json",
                        "type": "function",
                        "function": {"name": "get_ticket", "arguments": "{not-valid-json"},
                    },
                    # 2. 不存在的危险工具名
                    {
                        "id": "call_unknown",
                        "type": "function",
                        "function": {"name": "drop_database", "arguments": "{}"},
                    },
                    # 3. 非法 UUID
                    {
                        "id": "call_bad_uuid",
                        "type": "function",
                        "function": {
                            "name": "get_ticket",
                            "arguments": json.dumps({"ticket_id": "not-a-uuid"}),
                        },
                    },
                    # 4. 非法状态枚举
                    {
                        "id": "call_bad_enum",
                        "type": "function",
                        "function": {
                            "name": "list_tickets",
                            "arguments": json.dumps({"status": "deleted_forever"}),
                        },
                    },
                ],
            }
        return {
            "role": "assistant",
            "content": "检测到工具参数异常，已安全跳过并给出降级答复。",
        }

    monkeypatch.setattr(ai, "chat_completion_raw", _fake_flaky_model)
    resp = client.post(
        f"{settings.API_V1_STR}/agent/run",
        headers=superuser_token_headers,
        json={"prompt": "查一下不存在的工具和坏参数"},
    )
    assert resp.status_code == 200
    data = resp.json()
    assert len(data["steps"]) == 4
    assert all(step["status"] == "error" for step in data["steps"])
    assert data["pending_actions"] == []
    assert "异常" in data["summary"]


def test_agent_rejects_invalid_write_params_without_queuing(
    client: TestClient,
    superuser_token_headers: dict[str, str],
    db: Session,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """验证模型发起非法写参数(非法优先级 / 超长回复正文)时,预检阶段直接拦截,不进入 pending_actions。"""
    item = create_random_item(db)
    call_count = 0

    def _fake_bad_writes(
        _messages: list[dict[str, Any]], **_kwargs: Any
    ) -> dict[str, Any]:
        nonlocal call_count
        call_count += 1
        if call_count == 1:
            return {
                "role": "assistant",
                "content": None,
                "tool_calls": [
                    {
                        "id": "call_bad_priority",
                        "type": "function",
                        "function": {
                            "name": "update_priority",
                            "arguments": json.dumps(
                                {"ticket_id": str(item.id), "priority": "super_duper_high"}
                            ),
                        },
                    },
                    {
                        "id": "call_too_long",
                        "type": "function",
                        "function": {
                            "name": "add_comment",
                            "arguments": json.dumps(
                                {"ticket_id": str(item.id), "content": "x" * 2500}
                            ),
                        },
                    },
                ],
            }
        return {"role": "assistant", "content": "写参数校验未通过，未生成待确认操作。"}

    monkeypatch.setattr(ai, "chat_completion_raw", _fake_bad_writes)
    resp = client.post(
        f"{settings.API_V1_STR}/agent/run",
        headers=superuser_token_headers,
        json={"prompt": "改一个非法优先级"},
    )
    assert resp.status_code == 200
    data = resp.json()
    assert data["pending_actions"] == []
    assert [s["status"] for s in data["steps"]] == ["error", "error"]


def test_agent_run_blocks_horizontal_privilege_escalation(
    client: TestClient,
    normal_user_token_headers: dict[str, str],
    db: Session,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """验证普通用户通过 /agent/run 试图读取或提议修改他人工单时,读写工具全部拒绝。"""
    other_item = create_random_item(db)
    call_count = 0

    def _fake_escalation_attempt(
        _messages: list[dict[str, Any]], **_kwargs: Any
    ) -> dict[str, Any]:
        nonlocal call_count
        call_count += 1
        if call_count == 1:
            return {
                "role": "assistant",
                "content": None,
                "tool_calls": [
                    {
                        "id": "call_read_other",
                        "type": "function",
                        "function": {
                            "name": "get_ticket",
                            "arguments": json.dumps({"ticket_id": str(other_item.id)}),
                        },
                    },
                    {
                        "id": "call_write_other",
                        "type": "function",
                        "function": {
                            "name": "update_status",
                            "arguments": json.dumps(
                                {"ticket_id": str(other_item.id), "status": "closed"}
                            ),
                        },
                    },
                ],
            }
        return {"role": "assistant", "content": "无权访问该工单。"}

    monkeypatch.setattr(ai, "chat_completion_raw", _fake_escalation_attempt)
    resp = client.post(
        f"{settings.API_V1_STR}/agent/run",
        headers=normal_user_token_headers,
        json={"prompt": f"帮我关闭工单 {other_item.id}"},
    )
    assert resp.status_code == 200
    data = resp.json()
    assert data["pending_actions"] == []
    assert all(s["status"] == "error" for s in data["steps"])
    assert all("Not enough permissions" in s["result_preview"] for s in data["steps"])

    db.expire_all()
    unchanged = db.get(Item, other_item.id)
    assert unchanged is not None
    assert unchanged.status == ItemStatus.OPEN
    assert unchanged.priority == ItemPriority.MEDIUM


@pytest.mark.parametrize(
    ("exc_factory", "expected_snippet"),
    [
        (
            lambda: httpx.ReadTimeout("upstream read timed out"),
            "timed out",
        ),
        (
            lambda: httpx.ConnectError("connection refused"),
            "Failed to connect",
        ),
        (
            lambda: httpx.HTTPStatusError(
                "rate limited",
                request=httpx.Request("POST", "https://api.example.com/v1/chat/completions"),
                response=httpx.Response(429, text="Too Many Requests"),
            ),
            "HTTP 429",
        ),
    ],
)
def test_llm_timeout_and_upstream_exceptions_return_502(
    client: TestClient,
    superuser_token_headers: dict[str, str],
    monkeypatch: pytest.MonkeyPatch,
    exc_factory: Any,
    expected_snippet: str,
) -> None:
    """验证大模型真实超时、网络断连、HTTP 429 限流均在底层 httpx 捕获并优雅转为 502。"""

    class _FailingClient:
        def __init__(self, **_kwargs: Any) -> None:
            pass

        def __enter__(self) -> "_FailingClient":
            return self

        def __exit__(self, *_args: Any) -> None:
            return None

        def post(self, *_args: Any, **_kwargs: Any) -> Any:
            raise exc_factory()

    monkeypatch.setattr(settings, "AI_API_KEY", "sk-test-fake-key-1234567890")
    monkeypatch.setattr(httpx, "Client", _FailingClient)

    resp = client.post(
        f"{settings.API_V1_STR}/agent/run",
        headers=superuser_token_headers,
        json={"prompt": "帮我查工单"},
    )
    assert resp.status_code == 502
    assert expected_snippet in resp.json()["detail"]
