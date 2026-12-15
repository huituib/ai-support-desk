# ============================================================
# core/ai.py —— 通用大模型(OpenAI 兼容协议)调用服务层
# ------------------------------------------------------------
# 使用项目自带的 httpx 调用 /chat/completions 接口,兼容:
#   DeepSeek / 阿里云百炼(Qwen) / 智谱 GLM / OpenAI / Gemini 兼容端点
# 对外提供两个纯业务函数,供 routes/items.py 调用:
#   1. generate_reply_draft()    读取工单与历史对话,生成客服建议回复草稿
#   2. triage_ticket_priority()  分析工单紧急程度,返回推荐 priority + 一句话理由
# ============================================================

import json
import logging
import re
from typing import Any

import httpx

from app.core.config import settings
from app.models import Comment, Item, ItemPriority

logger = logging.getLogger(__name__)

# 发送给外部大模型前的敏感信息(PII)脱敏正则:
# 用 (?<!\d)/(?!\d) 代替 \b,确保中文紧挨数字(如 "手机号13812345678")也能精准匹配。
_SECRET_RE = re.compile(r"\bsk-[A-Za-z0-9_-]{16,}\b")
_EMAIL_RE = re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}")
_ID_CARD_RE = re.compile(r"(?<!\d)\d{17}[\dXx](?!\d)")
_PHONE_RE = re.compile(r"(?<!\d)1[3-9]\d{9}(?!\d)")


class AINotConfiguredError(RuntimeError):
    """未配置 AI_API_KEY 时抛出,路由层统一转为 503 Service Unavailable。"""


class AIServiceError(RuntimeError):
    """上游大模型调用失败、超时或返回格式异常时抛出,路由层统一转为 502 Bad Gateway。"""


def redact_pii(text: str) -> str:
    """对发往外部模型的文本做隐私脱敏:遮蔽密钥、邮箱、身份证号与手机号。"""
    text = _SECRET_RE.sub("[SECRET]", text)
    text = _EMAIL_RE.sub("[EMAIL]", text)
    text = _ID_CARD_RE.sub("[ID_CARD]", text)
    text = _PHONE_RE.sub("[PHONE]", text)
    return text


_redact_pii = redact_pii


def _build_ticket_context(
    item: Item, comments: list[tuple[Comment, str | None]]
) -> str:
    """将工单基本信息和历史回复整理成发给大模型的脱敏上下文(不外发真实邮箱与手机号)。"""
    safe_title = _redact_pii(item.title)
    safe_description = _redact_pii(item.description) if item.description else "(无补充描述)"
    lines = [
        f"工单标题: {safe_title}",
        f"当前状态: {item.status}",
        f"当前优先级: {item.priority}",
        f"问题描述: {safe_description}",
    ]
    if comments:
        lines.append("\n历史对话记录(按时间正序):")
        for comment, _author_email in comments:
            # 用角色标签替代真实邮箱/UUID,既保护隐私又让模型清晰区分客户与客服
            role_label = "客户" if comment.author_id == item.owner_id else "客服"
            lines.append(f"- [{role_label}]: {_redact_pii(comment.content)}")
    else:
        lines.append("\n历史对话记录: (暂无回复)")
    return "\n".join(lines)


def _chat_completion(
    messages: list[dict[str, str]], *, temperature: float = 0.3
) -> str:
    """调用 OpenAI 兼容的 /chat/completions 接口并返回模型回复文本。"""
    message = chat_completion_raw(messages, temperature=temperature)
    content = message.get("content")
    if not isinstance(content, str) or not content.strip():
        raise AIServiceError("AI service returned an empty response.")
    return content.strip()


def chat_completion_raw(
    messages: list[dict[str, Any]],
    *,
    tools: list[dict[str, Any]] | None = None,
    temperature: float = 0.2,
) -> dict[str, Any]:
    """调用 OpenAI 兼容的 /chat/completions 并返回完整的 choices[0].message 字典。

    供普通对话(_chat_completion)和 Agent Function Calling(带 tools 参数)共同复用。
    """
    if not settings.AI_API_KEY:
        raise AINotConfiguredError(
            "AI service is not configured. Please set AI_API_KEY in .env.local."
        )

    url = f"{settings.AI_API_BASE.rstrip('/')}/chat/completions"
    headers = {
        "Authorization": f"Bearer {settings.AI_API_KEY}",
        "Content-Type": "application/json",
    }
    payload: dict[str, Any] = {
        "model": settings.AI_MODEL,
        "messages": messages,
        "temperature": temperature,
    }
    if tools:
        payload["tools"] = tools
        payload["tool_choice"] = "auto"

    # 连接超时保持 10s 快速失败,读取超时放宽到 AI_TIMEOUT_SECONDS(默认 90s),
    # 适配深度推理模型(如 deepseek-v4-pro)多工具调用与长总结生成场景。
    timeout = httpx.Timeout(
        connect=10.0,
        read=settings.AI_TIMEOUT_SECONDS,
        write=30.0,
        pool=10.0,
    )

    try:
        with httpx.Client(timeout=timeout, proxy=settings.AI_HTTP_PROXY) as client:
            response = client.post(url, headers=headers, json=payload)
            response.raise_for_status()
            data = response.json()
    except httpx.TimeoutException as exc:
        logger.warning("AI upstream timeout: %s", exc)
        raise AIServiceError("AI service timed out. Please try again later.") from exc
    except httpx.HTTPStatusError as exc:
        logger.warning(
            "AI upstream HTTP error %s: %s",
            exc.response.status_code,
            exc.response.text[:300],
        )
        raise AIServiceError(
            f"AI upstream returned HTTP {exc.response.status_code}."
        ) from exc
    except (httpx.RequestError, ValueError) as exc:
        logger.warning("AI upstream request failed: %s", exc)
        raise AIServiceError("Failed to connect to AI service.") from exc

    try:
        message = data["choices"][0]["message"]
    except (KeyError, IndexError, TypeError) as exc:
        raise AIServiceError("Unexpected response format from AI service.") from exc

    if not isinstance(message, dict):
        raise AIServiceError("Unexpected message format from AI service.")
    return message


def generate_reply_draft(
    item: Item, comments: list[tuple[Comment, str | None]]
) -> str:
    """根据工单内容与历史对话,生成一段可直接编辑发送的客服回复草稿。"""
    context = _build_ticket_context(item, comments)
    messages = [
        {
            "role": "system",
            "content": (
                "你是一名专业、耐心、表达简洁的技术支持客服助手。"
                "请根据工单信息和历史对话，起草一条可以直接发给用户的回复草稿。"
                "要求：\n"
                "1. 使用与工单相同的语言回复（中文工单用中文，英文工单用英文）；\n"
                "2. 直接给出清晰可执行的排查步骤或回应，不编造未核实的事实；\n"
                "3. 只输出回复正文，不要加“草稿如下：”之类的多余说明。"
            ),
        },
        {
            "role": "user",
            "content": f"请为以下工单生成一条客服回复草稿：\n\n{context}",
        },
    ]
    return _chat_completion(messages, temperature=0.4)


def _parse_triage_json(raw: str) -> tuple[ItemPriority, str]:
    """容错解析模型返回的 JSON(自动剥离可能的 ```json 代码块包裹)。"""
    cleaned = raw.strip()
    fence_match = re.search(r"```(?:json)?\s*(\{.*?\})\s*```", cleaned, re.DOTALL)
    if fence_match:
        cleaned = fence_match.group(1)

    try:
        parsed = json.loads(cleaned)
    except json.JSONDecodeError as exc:
        raise AIServiceError("AI returned invalid JSON for priority triage.") from exc

    priority_raw = str(parsed.get("priority", "")).strip().lower()
    reason = str(parsed.get("reason", "")).strip()
    try:
        priority = ItemPriority(priority_raw)
    except ValueError as exc:
        raise AIServiceError(
            f"AI returned unsupported priority value: {priority_raw!r}."
        ) from exc

    if not reason:
        reason = "基于工单描述与影响范围自动评估。"
    return priority, reason


def triage_ticket_priority(
    item: Item, comments: list[tuple[Comment, str | None]]
) -> tuple[ItemPriority, str]:
    """分析工单紧急程度,返回 (推荐优先级 ItemPriority, 一句话理由)。"""
    context = _build_ticket_context(item, comments)
    messages = [
        {
            "role": "system",
            "content": (
                "你是工单分诊专家，需要根据工单内容判断其优先级，严格从以下 4 个值中选一个：\n"
                "- urgent：系统宕机、安全/盗号风险、大面积阻断或资金交易故障\n"
                "- high：核心功能不可用、严重影响当前业务推进\n"
                "- medium：一般功能异常、有替代方案的常规问题\n"
                "- low：使用咨询、界面小瑕疵、优化建议\n\n"
                "请只返回严格 JSON，不要包含任何额外文字，格式为：\n"
                '{"priority": "high", "reason": "用一句简短的话说明判定理由"}'
            ),
        },
        {
            "role": "user",
            "content": f"请评估以下工单的优先级：\n\n{context}",
        },
    ]
    raw = _chat_completion(messages, temperature=0.1)
    return _parse_triage_json(raw)
