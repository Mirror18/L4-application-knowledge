"""代码沙箱执行器：统一委托 L2 Agent 运行时执行测试（`POST /v1/runs` + test_runner MCP）。

L4 不再内置本地命令执行沙箱：测试执行能力（命令白名单 / 超时 / 输出截断）由 L2 的
`test_runner` MCP Server 提供，避免跨层重复实现同一能力。
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from app_server.clients.l2_agent import L2AgentClient
from app_server.config import Settings


@dataclass
class SandboxResult:
    """一次沙箱测试执行结果。"""

    status: str  # passed / failed / skipped
    output: str
    exit_code: int = 0
    command: str = ""

    @property
    def passed(self) -> bool:
        return self.status == "passed"


def _extract_json(text: str) -> dict[str, Any] | None:
    """从工具返回文本中解析 JSON 对象（容忍前后解释文字/代码围栏）。"""
    raw = (text or "").strip()
    if not raw:
        return None
    candidates = [raw]
    start, end = raw.find("{"), raw.rfind("}")
    if start != -1 and end > start:
        candidates.append(raw[start : end + 1])
    for candidate in candidates:
        try:
            data = json.loads(candidate)
        except (json.JSONDecodeError, TypeError):
            continue
        if isinstance(data, dict):
            return data
    return None


class L2Sandbox:
    """通过 L2 Agent 运行时 + 可配置 MCP 测试工具执行测试。"""

    def __init__(
        self,
        client: L2AgentClient,
        *,
        model: str | None = None,
        tool: str = "test_runner.run_tests",
    ) -> None:
        self.client = client
        self.model = model
        if "." in tool:
            self.server, self.tool_name = tool.split(".", 1)
        else:
            self.server, self.tool_name = "", tool

    async def run_tests(
        self,
        workdir: str | Path,
        *,
        command: list[str] | None = None,
        trace_id: str | None = None,
        parent_span_id: str | None = None,
    ) -> SandboxResult:
        cmd = " ".join(command or ["pytest", "-q"])
        full_tool = f"{self.server}.{self.tool_name}" if self.server else self.tool_name
        task = (
            f"请调用工具 {full_tool} 执行测试，参数："
            f'{{"workdir": "{Path(workdir).resolve()}", "command": "{cmd}", "timeout_s": 120}}。'
            " 拿到工具结果后原样复述工具返回的 JSON，不要改写。"
        )
        try:
            data = await self.client.run_task(
                task,
                model=self.model,
                tools_allow=[full_tool],
                max_turns=4,
                trace_id=trace_id,
                parent_span_id=parent_span_id,
            )
        except Exception as exc:  # noqa: BLE001 - L2 不可用时降级为 skipped
            return SandboxResult(status="skipped", output=f"L2 沙箱不可用: {exc}", command=cmd)
        if data.get("status") != "ok":
            return SandboxResult(
                status="failed",
                output=str(data.get("final_answer") or data.get("error") or "L2 Agent 运行失败"),
                command=cmd,
            )
        tool_calls = [tc for tc in (data.get("tool_calls") or []) if isinstance(tc, dict)]
        matched = [
            tc for tc in tool_calls
            if (self.tool_name and tc.get("tool") == self.tool_name)
            or (self.server and tc.get("server") == self.server)
        ]
        if not matched:
            return SandboxResult(
                status="skipped",
                output=(
                    f"L2 未调用 {full_tool} 工具（tool_calls 为空或未匹配），"
                    "无法判定测试结果；请确认 L2 已启用该 MCP Server 且模型支持工具调用。"
                ),
                command=cmd,
            )
        call = matched[-1]
        if call.get("is_error") or call.get("denied"):
            return SandboxResult(
                status="failed",
                output=str(call.get("result") or "测试工具调用失败"),
                command=cmd,
            )
        parsed = _extract_json(str(call.get("result") or ""))
        if parsed is None:
            return SandboxResult(
                status="skipped",
                output=f"无法解析 test_runner 返回结果: {str(call.get('result'))[:500]}",
                command=cmd,
            )
        status = str(parsed.get("status") or "failed")
        if status not in {"passed", "failed", "skipped"}:
            status = "failed"
        return SandboxResult(
            status=status,
            output=str(parsed.get("output") or ""),
            exit_code=int(parsed.get("exit_code") or 0),
            command=str(parsed.get("command") or cmd),
        )


class _MissingSandbox:
    """未配置 L2 客户端时的兜底：明确 skipped，不重复实现本地沙箱。"""

    async def run_tests(
        self,
        workdir: str | Path,
        *,
        command: list[str] | None = None,
        trace_id: str | None = None,
        parent_span_id: str | None = None,
    ) -> SandboxResult:
        cmd = " ".join(command or ["pytest", "-q"])
        return SandboxResult(
            status="skipped",
            output="未配置 L2 Agent 客户端，无法委托测试沙箱执行",
            command=cmd,
        )


def build_sandbox(settings: Settings, *, l2_client: L2AgentClient | None = None):
    """创建沙箱实现：统一走 L2（测试执行能力由 L2 提供，工具名可配置）。"""
    if l2_client is not None:
        return L2Sandbox(l2_client, model=settings.default_model, tool=settings.sandbox_tool)
    return _MissingSandbox()


__all__ = ["SandboxResult", "L2Sandbox", "build_sandbox"]
