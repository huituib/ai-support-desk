# ============================================================
# scripts/mcp_client_demo.py —— 标准 MCP Client + 大模型自然语言演示脚本
# ------------------------------------------------------------
# 完整演示一个外部 MCP 客户端如何“零硬编码”接入工单系统:
#   1. 登录 FastAPI 获取 Bearer JWT Token
#   2. MCP initialize 握手 + notifications/initialized 通知
#   3. MCP resources/read 读取实时工单统计资源 (tickets://summary)
#   4. MCP tools/list 动态发现所有可用工具及其 JSON Schema
#   5. 把发现到的 MCP 工具交给 DeepSeek,按用户自然语言自主调用
#      MCP tools/call 查询工单并输出汇总结论
#
# 容器内运行示例:
#   # 默认自然语言演示(会调用 DeepSeek + MCP tools/call):
#   docker compose -p ai-support-desk exec backend python scripts/mcp_client_demo.py
#
#   # 自定义自然语言指令:
#   docker compose -p ai-support-desk exec backend python scripts/mcp_client_demo.py ^
#     --prompt "帮我查询所有尚未处理的紧急或高优先级工单，并汇总客户遇到的问题"
#
#   # 纯协议验证模式(不调用大模型,不消耗 Token):
#   docker compose -p ai-support-desk exec backend python scripts/mcp_client_demo.py --no-llm
# ============================================================
# ruff: noqa: T201

import argparse
import json
import os
import sys
from typing import Any

import httpx


class SupportDeskMCPClient:
    """极简 MCP Streamable HTTP 客户端(标准 JSON-RPC 2.0 + Bearer JWT)。"""

    def __init__(self, base_url: str, token: str, timeout: float = 30.0) -> None:
        self.mcp_url = f"{base_url.rstrip('/')}/api/v1/mcp"
        self._headers = {
            "Authorization": f"Bearer {token}",
            "Content-Type": "application/json",
        }
        self._req_id = 0
        self._http = httpx.Client(timeout=timeout)

    def close(self) -> None:
        self._http.close()

    def _next_id(self) -> int:
        self._req_id += 1
        return self._req_id

    def request(self, method: str, params: dict[str, Any] | None = None) -> dict[str, Any]:
        payload: dict[str, Any] = {
            "jsonrpc": "2.0",
            "id": self._next_id(),
            "method": method,
            "params": params or {},
        }
        resp = self._http.post(self.mcp_url, headers=self._headers, json=payload)
        resp.raise_for_status()
        data: dict[str, Any] = resp.json()
        if "error" in data:
            raise RuntimeError(f"MCP error ({method}): {data['error']}")
        return data["result"]

    def notify(self, method: str, params: dict[str, Any] | None = None) -> None:
        payload: dict[str, Any] = {
            "jsonrpc": "2.0",
            "method": method,
            "params": params or {},
        }
        resp = self._http.post(self.mcp_url, headers=self._headers, json=payload)
        resp.raise_for_status()

    def initialize(self) -> dict[str, Any]:
        result = self.request(
            "initialize",
            {
                "protocolVersion": "2025-03-26",
                "capabilities": {},
                "clientInfo": {"name": "ai-support-desk-cli-client", "version": "1.0.0"},
            },
        )
        self.notify("notifications/initialized")
        return result

    def list_tools(self) -> list[dict[str, Any]]:
        result = self.request("tools/list")
        return list(result.get("tools", []))

    def call_tool(self, name: str, arguments: dict[str, Any]) -> tuple[str, bool]:
        result = self.request("tools/call", {"name": name, "arguments": arguments})
        contents = result.get("content") or []
        text = "\n".join(
            item.get("text", "") for item in contents if item.get("type") == "text"
        )
        return text, bool(result.get("isError", False))

    def read_resource(self, uri: str) -> str:
        result = self.request("resources/read", {"uri": uri})
        contents = result.get("contents") or []
        return "\n".join(item.get("text", "") for item in contents)


def login_for_token(base_url: str, email: str, password: str) -> str:
    resp = httpx.post(
        f"{base_url.rstrip('/')}/api/v1/login/access-token",
        data={"username": email, "password": password},
        timeout=15.0,
    )
    resp.raise_for_status()
    return str(resp.json()["access_token"])


def mcp_tools_to_openai_tools(mcp_tools: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """将 MCP tools/list 动态发现到的菜单转换为大模型 Function Calling 格式。"""
    return [
        {
            "type": "function",
            "function": {
                "name": tool["name"],
                "description": tool.get("description", ""),
                "parameters": tool.get("inputSchema", {"type": "object", "properties": {}}),
            },
        }
        for tool in mcp_tools
    ]


def run_llm_with_mcp(
    mcp_client: SupportDeskMCPClient,
    mcp_tools: list[dict[str, Any]],
    prompt: str,
    max_steps: int = 5,
) -> str:
    api_key = os.getenv("AI_API_KEY")
    api_base = os.getenv("AI_API_BASE", "https://api.deepseek.com/v1").rstrip("/")
    model = os.getenv("AI_MODEL", "deepseek-chat")
    proxy = os.getenv("AI_HTTP_PROXY") or None
    timeout_sec = float(os.getenv("AI_TIMEOUT_SECONDS", "90.0"))

    if not api_key:
        raise RuntimeError("AI_API_KEY is not set. Run with --no-llm or configure .env.local.")

    openai_tools = mcp_tools_to_openai_tools(mcp_tools)
    messages: list[dict[str, Any]] = [
        {
            "role": "system",
            "content": (
                "你是一个连接到智能工单系统 MCP Server 的 AI 助手。"
                "请优先通过 MCP 工具查询真实数据后再回答用户问题。"
                "对于写操作工具，未经用户明确要求不要传 confirm=true。"
            ),
        },
        {"role": "user", "content": prompt},
    ]

    timeout = httpx.Timeout(connect=10.0, read=timeout_sec, write=30.0, pool=10.0)
    with httpx.Client(timeout=timeout, proxy=proxy) as llm_http:
        for step in range(1, max_steps + 1):
            resp = llm_http.post(
                f"{api_base}/chat/completions",
                headers={
                    "Authorization": f"Bearer {api_key}",
                    "Content-Type": "application/json",
                },
                json={
                    "model": model,
                    "messages": messages,
                    "tools": openai_tools,
                    "tool_choice": "auto",
                    "temperature": 0.2,
                },
            )
            resp.raise_for_status()
            assistant_msg = resp.json()["choices"][0]["message"]
            tool_calls = assistant_msg.get("tool_calls") or []

            stored: dict[str, Any] = {
                "role": "assistant",
                "content": assistant_msg.get("content"),
            }
            if tool_calls:
                stored["tool_calls"] = tool_calls
            messages.append(stored)

            if not tool_calls:
                return str(assistant_msg.get("content") or "").strip()

            for tc in tool_calls:
                fn = tc.get("function") or {}
                tool_name = str(fn.get("name") or "")
                raw_args = fn.get("arguments") or "{}"
                args = json.loads(raw_args)
                print(f"  [Step {step}] MCP tools/call -> {tool_name}({json.dumps(args, ensure_ascii=False)})")
                result_text, is_error = mcp_client.call_tool(tool_name, args)
                preview = result_text if len(result_text) <= 160 else f"{result_text[:160]}..."
                status_tag = "ERROR" if is_error else "OK"
                print(f"           <- [{status_tag}] {preview}")
                messages.append(
                    {
                        "role": "tool",
                        "tool_call_id": tc["id"],
                        "content": result_text,
                    }
                )

    return "已达到最大调用轮数上限，请查看上方 MCP 工具执行记录。"


def main() -> int:
    parser = argparse.ArgumentParser(description="AI Support Desk MCP Client Demo")
    parser.add_argument(
        "--base-url",
        default=os.getenv("MCP_DEMO_BASE_URL", "http://127.0.0.1:8000"),
        help="FastAPI 服务地址(容器内默认 http://127.0.0.1:8000)",
    )
    parser.add_argument(
        "--email",
        default=os.getenv("FIRST_SUPERUSER", "admin@example.com"),
        help="登录邮箱",
    )
    parser.add_argument(
        "--password",
        default=os.getenv("FIRST_SUPERUSER_PASSWORD", "changethis"),
        help="登录密码",
    )
    parser.add_argument(
        "--prompt",
        default="帮我查询所有尚未处理的工单，并汇总客户遇到的问题和最紧急的一项。",
        help="自然语言指令",
    )
    parser.add_argument(
        "--no-llm",
        action="store_true",
        help="仅验证 MCP 协议握手、资源读取、工具发现与 list_tickets，不调用大模型",
    )
    args = parser.parse_args()

    print(f"[1/4] 登录获取 JWT Token ({args.email})...")
    token = login_for_token(args.base_url, args.email, args.password)

    client = SupportDeskMCPClient(args.base_url, token)
    try:
        print("[2/4] MCP 握手 (initialize + notifications/initialized)...")
        init_info = client.initialize()
        server = init_info["serverInfo"]
        print(
            f"      已连接: {server['name']} v{server['version']} "
            f"(protocol={init_info['protocolVersion']})"
        )

        print("[3/4] 读取 MCP 资源 (resources/read tickets://summary)...")
        summary_text = client.read_resource("tickets://summary")
        print(f"      当前统计: {summary_text}")

        print("[4/4] 动态发现 MCP 工具菜单 (tools/list)...")
        tools = client.list_tools()
        tool_names = [t["name"] for t in tools]
        print(f"      共发现 {len(tools)} 个工具: {', '.join(tool_names)}")

        if args.no_llm:
            print("\n[--no-llm 模式] 直接调用 MCP tools/call -> list_tickets(limit=5):")
            text, is_err = client.call_tool("list_tickets", {"limit": 5})
            print(f"isError={is_err}\n{text}")
            return 0

        print(f"\n[MCP + LLM 自然语言任务] 指令：{args.prompt}")
        answer = run_llm_with_mcp(client, tools, args.prompt)
        print("\n================ 最终回答 ================\n")
        print(answer)
        print("\n==========================================")
        return 0
    finally:
        client.close()


if __name__ == "__main__":
    sys.exit(main())
