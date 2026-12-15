import uuid

import pytest
from fastapi.testclient import TestClient
from sqlmodel import Session

from app.core import ai
from app.core.config import settings
from tests.utils.item import create_random_item


def test_create_item(
    client: TestClient, superuser_token_headers: dict[str, str]
) -> None:
    data = {"title": "Foo", "description": "Fighters"}
    response = client.post(
        f"{settings.API_V1_STR}/items/",
        headers=superuser_token_headers,
        json=data,
    )
    assert response.status_code == 200
    content = response.json()
    assert content["title"] == data["title"]
    assert content["description"] == data["description"]
    assert content["status"] == "open"
    assert content["priority"] == "medium"
    assert "id" in content
    assert "owner_id" in content


def test_read_item(
    client: TestClient, superuser_token_headers: dict[str, str], db: Session
) -> None:
    item = create_random_item(db)
    response = client.get(
        f"{settings.API_V1_STR}/items/{item.id}",
        headers=superuser_token_headers,
    )
    assert response.status_code == 200
    content = response.json()
    assert content["title"] == item.title
    assert content["description"] == item.description
    assert content["id"] == str(item.id)
    assert content["owner_id"] == str(item.owner_id)


def test_read_item_not_found(
    client: TestClient, superuser_token_headers: dict[str, str]
) -> None:
    response = client.get(
        f"{settings.API_V1_STR}/items/{uuid.uuid4()}",
        headers=superuser_token_headers,
    )
    assert response.status_code == 404
    content = response.json()
    assert content["detail"] == "Item not found"


def test_read_item_not_enough_permissions(
    client: TestClient, normal_user_token_headers: dict[str, str], db: Session
) -> None:
    item = create_random_item(db)
    response = client.get(
        f"{settings.API_V1_STR}/items/{item.id}",
        headers=normal_user_token_headers,
    )
    assert response.status_code == 403
    content = response.json()
    assert content["detail"] == "Not enough permissions"


def test_read_items(
    client: TestClient, superuser_token_headers: dict[str, str], db: Session
) -> None:
    create_random_item(db)
    create_random_item(db)
    response = client.get(
        f"{settings.API_V1_STR}/items/",
        headers=superuser_token_headers,
    )
    assert response.status_code == 200
    content = response.json()
    assert len(content["data"]) >= 2


def test_update_item(
    client: TestClient, superuser_token_headers: dict[str, str], db: Session
) -> None:
    item = create_random_item(db)
    data = {"title": "Updated title", "description": "Updated description"}
    response = client.put(
        f"{settings.API_V1_STR}/items/{item.id}",
        headers=superuser_token_headers,
        json=data,
    )
    assert response.status_code == 200
    content = response.json()
    assert content["title"] == data["title"]
    assert content["description"] == data["description"]
    assert content["id"] == str(item.id)
    assert content["owner_id"] == str(item.owner_id)


def test_update_item_not_found(
    client: TestClient, superuser_token_headers: dict[str, str]
) -> None:
    data = {"title": "Updated title", "description": "Updated description"}
    response = client.put(
        f"{settings.API_V1_STR}/items/{uuid.uuid4()}",
        headers=superuser_token_headers,
        json=data,
    )
    assert response.status_code == 404
    content = response.json()
    assert content["detail"] == "Item not found"


def test_update_item_not_enough_permissions(
    client: TestClient, normal_user_token_headers: dict[str, str], db: Session
) -> None:
    item = create_random_item(db)
    data = {"title": "Updated title", "description": "Updated description"}
    response = client.put(
        f"{settings.API_V1_STR}/items/{item.id}",
        headers=normal_user_token_headers,
        json=data,
    )
    assert response.status_code == 403
    content = response.json()
    assert content["detail"] == "Not enough permissions"


def test_delete_item(
    client: TestClient, superuser_token_headers: dict[str, str], db: Session
) -> None:
    item = create_random_item(db)
    response = client.delete(
        f"{settings.API_V1_STR}/items/{item.id}",
        headers=superuser_token_headers,
    )
    assert response.status_code == 200
    content = response.json()
    assert content["message"] == "Item deleted successfully"


def test_delete_item_not_found(
    client: TestClient, superuser_token_headers: dict[str, str]
) -> None:
    response = client.delete(
        f"{settings.API_V1_STR}/items/{uuid.uuid4()}",
        headers=superuser_token_headers,
    )
    assert response.status_code == 404
    content = response.json()
    assert content["detail"] == "Item not found"


def test_delete_item_not_enough_permissions(
    client: TestClient, normal_user_token_headers: dict[str, str], db: Session
) -> None:
    item = create_random_item(db)
    response = client.delete(
        f"{settings.API_V1_STR}/items/{item.id}",
        headers=normal_user_token_headers,
    )
    assert response.status_code == 403
    content = response.json()
    assert content["detail"] == "Not enough permissions"


# ── 以下为 Iter 2 新增的工单 status 自动化测试 ──────────────────


def test_update_item_status_only(
    client: TestClient, superuser_token_headers: dict[str, str], db: Session
) -> None:
    """只传 status 局部更新时,应修改状态且保留原标题和描述。"""
    item = create_random_item(db)
    response = client.put(
        f"{settings.API_V1_STR}/items/{item.id}",
        headers=superuser_token_headers,
        json={"status": "resolved"},
    )
    assert response.status_code == 200
    content = response.json()
    assert content["status"] == "resolved"
    assert content["title"] == item.title
    assert content["description"] == item.description


def test_read_items_filter_by_status(
    client: TestClient, superuser_token_headers: dict[str, str], db: Session
) -> None:
    """按 ?status=resolved 筛选时,只返回匹配状态的记录且不包含 open 记录。"""
    open_item = create_random_item(db)
    resolved_item = create_random_item(db)
    client.put(
        f"{settings.API_V1_STR}/items/{resolved_item.id}",
        headers=superuser_token_headers,
        json={"status": "resolved"},
    )

    response = client.get(
        f"{settings.API_V1_STR}/items/",
        headers=superuser_token_headers,
        params={"status": "resolved"},
    )
    assert response.status_code == 200
    content = response.json()
    returned_ids = {item["id"] for item in content["data"]}
    assert str(resolved_item.id) in returned_ids
    assert str(open_item.id) not in returned_ids
    assert all(item["status"] == "resolved" for item in content["data"])
    assert content["count"] >= 1


def test_update_item_invalid_status(
    client: TestClient, superuser_token_headers: dict[str, str], db: Session
) -> None:
    """传入枚举之外的非法状态值时,FastAPI 应直接返回 422 校验失败。"""
    item = create_random_item(db)
    response = client.put(
        f"{settings.API_V1_STR}/items/{item.id}",
        headers=superuser_token_headers,
        json={"status": "invalid_status"},
    )
    assert response.status_code == 422


# ── 以下为 Iter 4A 新增的优先级 priority 与嵌套评论 Comment 测试 ─


def test_update_priority_and_combined_filter(
    client: TestClient, superuser_token_headers: dict[str, str], db: Session
) -> None:
    """验证更新 priority、按 status+priority 组合筛选以及非法 priority 返 422。"""
    urgent_item = create_random_item(db)
    medium_item = create_random_item(db)

    update_resp = client.put(
        f"{settings.API_V1_STR}/items/{urgent_item.id}",
        headers=superuser_token_headers,
        json={"priority": "urgent"},
    )
    assert update_resp.status_code == 200
    assert update_resp.json()["priority"] == "urgent"

    # 非法优先级必须被 422 拦截
    bad_resp = client.put(
        f"{settings.API_V1_STR}/items/{urgent_item.id}",
        headers=superuser_token_headers,
        json={"priority": "super_high"},
    )
    assert bad_resp.status_code == 422

    # 组合筛选 ?status=open&priority=urgent
    list_resp = client.get(
        f"{settings.API_V1_STR}/items/",
        headers=superuser_token_headers,
        params={"status": "open", "priority": "urgent"},
    )
    assert list_resp.status_code == 200
    content = list_resp.json()
    returned_ids = {item["id"] for item in content["data"]}
    assert str(urgent_item.id) in returned_ids
    assert str(medium_item.id) not in returned_ids
    assert all(
        item["status"] == "open" and item["priority"] == "urgent"
        for item in content["data"]
    )


def test_create_and_read_item_comments(
    client: TestClient, superuser_token_headers: dict[str, str], db: Session
) -> None:
    """验证在工单下连续发表 2 条评论后,按时间正序查出且附带 author_email。"""
    item = create_random_item(db)

    r1 = client.post(
        f"{settings.API_V1_STR}/items/{item.id}/comments",
        headers=superuser_token_headers,
        json={"content": "第一条回复：正在排查"},
    )
    assert r1.status_code == 200
    c1 = r1.json()
    assert c1["content"] == "第一条回复：正在排查"
    assert c1["item_id"] == str(item.id)
    assert c1["author_email"] == settings.FIRST_SUPERUSER

    r2 = client.post(
        f"{settings.API_V1_STR}/items/{item.id}/comments",
        headers=superuser_token_headers,
        json={"content": "第二条回复：已定位原因"},
    )
    assert r2.status_code == 200

    list_resp = client.get(
        f"{settings.API_V1_STR}/items/{item.id}/comments",
        headers=superuser_token_headers,
    )
    assert list_resp.status_code == 200
    content = list_resp.json()
    assert content["count"] == 2
    assert [c["content"] for c in content["data"]] == [
        "第一条回复：正在排查",
        "第二条回复：已定位原因",
    ]
    assert all(c["author_email"] == settings.FIRST_SUPERUSER for c in content["data"])


def test_item_comments_permissions_and_not_found(
    client: TestClient, normal_user_token_headers: dict[str, str], db: Session
) -> None:
    """验证普通用户无权读写别人工单的评论(403),以及不存在的工单返 404。"""
    other_item = create_random_item(db)

    read_forbidden = client.get(
        f"{settings.API_V1_STR}/items/{other_item.id}/comments",
        headers=normal_user_token_headers,
    )
    assert read_forbidden.status_code == 403

    create_forbidden = client.post(
        f"{settings.API_V1_STR}/items/{other_item.id}/comments",
        headers=normal_user_token_headers,
        json={"content": "试图越权留言"},
    )
    assert create_forbidden.status_code == 403

    not_found = client.get(
        f"{settings.API_V1_STR}/items/{uuid.uuid4()}/comments",
        headers=normal_user_token_headers,
    )
    assert not_found.status_code == 404


# ── 以下为 Iter 5 新增的 AI 建议回复与智能分诊自动化测试 ─────────
# 使用 pytest 的 monkeypatch 临时替换底层大模型调用:
# 既验证完整路由/鉴权/JSON 解析逻辑,又 0 费用、不依赖外网。


def test_ai_reply_and_triage_success(
    client: TestClient,
    superuser_token_headers: dict[str, str],
    db: Session,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """验证 AI 回复草稿与智能分诊(含代码块包裹 JSON 容错解析)正常返回 200。"""
    item = create_random_item(db)

    monkeypatch.setattr(
        ai,
        "_chat_completion",
        lambda _messages, **_kwargs: "您好，我们已收到您的反馈，请先尝试清理浏览器缓存后重试。",
    )
    reply_resp = client.post(
        f"{settings.API_V1_STR}/items/{item.id}/ai-reply",
        headers=superuser_token_headers,
    )
    assert reply_resp.status_code == 200
    assert "清理浏览器缓存" in reply_resp.json()["draft"]

    # 故意返回带 ```json 代码块包裹的响应,验证 _parse_triage_json 的容错能力
    monkeypatch.setattr(
        ai,
        "_chat_completion",
        lambda _messages, **_kwargs: '```json\n{"priority": "urgent", "reason": "影响核心登录流程"}\n```',
    )
    triage_resp = client.post(
        f"{settings.API_V1_STR}/items/{item.id}/ai-triage",
        headers=superuser_token_headers,
    )
    assert triage_resp.status_code == 200
    content = triage_resp.json()
    assert content["suggested_priority"] == "urgent"
    assert content["reason"] == "影响核心登录流程"


def test_ai_endpoints_not_configured_returns_503(
    client: TestClient,
    superuser_token_headers: dict[str, str],
    db: Session,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """未配置 AI_API_KEY 时应优雅返回 503 而不是 500 崩溃。"""
    item = create_random_item(db)
    monkeypatch.setattr(settings, "AI_API_KEY", None)

    response = client.post(
        f"{settings.API_V1_STR}/items/{item.id}/ai-reply",
        headers=superuser_token_headers,
    )
    assert response.status_code == 503


def test_ai_endpoints_permissions_and_upstream_error(
    client: TestClient,
    superuser_token_headers: dict[str, str],
    normal_user_token_headers: dict[str, str],
    db: Session,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """验证普通用户无权对别人工单调用 AI(403),以及上游故障优雅返回 502。"""
    item = create_random_item(db)

    forbidden = client.post(
        f"{settings.API_V1_STR}/items/{item.id}/ai-triage",
        headers=normal_user_token_headers,
    )
    assert forbidden.status_code == 403

    def _raise_upstream_error(*_args: object, **_kwargs: object) -> str:
        raise ai.AIServiceError("AI service timed out.")

    monkeypatch.setattr(ai, "_chat_completion", _raise_upstream_error)
    bad_gateway = client.post(
        f"{settings.API_V1_STR}/items/{item.id}/ai-reply",
        headers=superuser_token_headers,
    )
    assert bad_gateway.status_code == 502


def test_ai_context_redacts_pii_and_emails(
    client: TestClient,
    superuser_token_headers: dict[str, str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """验证发给大模型的 Prompt 不含用户真实邮箱,且正文邮箱/手机号/密钥已自动脱敏。"""
    create_resp = client.post(
        f"{settings.API_V1_STR}/items/",
        headers=superuser_token_headers,
        json={
            "title": "账号登录异常",
            "description": "我邮箱tom@secret.com，手机号13812345678一直收不到验证码",
        },
    )
    assert create_resp.status_code == 200
    item_id = create_resp.json()["id"]

    client.post(
        f"{settings.API_V1_STR}/items/{item_id}/comments",
        headers=superuser_token_headers,
        json={"content": "补充我的密钥 sk-abcdef1234567890abcd 和身份证 11010119900101123X"},
    )

    captured_messages: list[dict[str, str]] = []

    def _capture_completion(
        messages: list[dict[str, str]], **_kwargs: object
    ) -> str:
        captured_messages.extend(messages)
        return "已收到，我们会尽快为您排查。"

    monkeypatch.setattr(ai, "_chat_completion", _capture_completion)
    resp = client.post(
        f"{settings.API_V1_STR}/items/{item_id}/ai-reply",
        headers=superuser_token_headers,
    )
    assert resp.status_code == 200

    prompt_text = "\n".join(m["content"] for m in captured_messages)
    # 绝不能出现发帖人真实账号邮箱与正文中的隐私信息
    assert settings.FIRST_SUPERUSER not in prompt_text
    assert "tom@secret.com" not in prompt_text
    assert "13812345678" not in prompt_text
    assert "sk-abcdef1234567890abcd" not in prompt_text
    assert "11010119900101123X" not in prompt_text
    # 确认替换为角色标签与脱敏占位符
    assert "[客户]" in prompt_text
    assert "[EMAIL]" in prompt_text
    assert "[PHONE]" in prompt_text
    assert "[SECRET]" in prompt_text
    assert "[ID_CARD]" in prompt_text
