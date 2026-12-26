"""代码沙箱执行器：本地子进程隔离运行测试，或委托 L2 Agent 运行时。"""

from __future__ import annotations

import asyncio
import os
import re
import sys
from dataclasses import dataclass
from pathlib import Path

from app_server.clients.l2_agent import L2AgentClient
from app_server.config import Settings

_ALLOWED_COMMANDS = {
    "pytest",
    "python",
    "python3",
    "unittest",
}
_SAFE_TOKEN_RE = re.compile(r"^[A-Za-z0-9_./:=@-]+$")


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


def _sanitize_command(command: list[str]) -> list[str]:
    """只允许白名单解释器与安全参数，拒绝 shell 元字符。"""
    if not command:
        raise ValueError("沙箱命令不能为空")
    head = Path(command[0]).name
    if head not in _ALLOWED_COMMANDS:
        raise ValueError(f"沙箱不允许执行该命令: {command[0]}")
    for token in command[1:]:
        if not _SAFE_TOKEN_RE.match(token) or ".." in token:
            raise ValueError(f"沙箱命令参数非法: {token!r}")
    return command


class LocalSandbox:
    """本地子进程沙箱：在指定工作目录内运行测试命令，带超时与输出截断。"""

    def __init__(self, *, timeout: float = 60.0, max_output_chars: int = 8000) -> None:
        self.timeout = timeout
        self.max_output_chars = max_output_chars

    async def run_tests(
        self,
        workdir: str | Path,
        *,
        command: list[str] | None = None,
        env: dict[str, str] | None = None,
    ) -> SandboxResult:
        """运行测试命令（默认 `pytest -q`）。"""
        workdir_path = Path(workdir).resolve()
        if not workdir_path.is_dir():
            return SandboxResult(status="skipped", output=f"工作目录不存在: {workdir_path}")
        cmd = _sanitize_command(list(command or ["pytest", "-q"]))
        # 用当前解释器执行 python/pytest，避免 PATH 依赖
        executable = cmd[0]
        if executable in {"python", "python3"}:
            cmd = [sys.executable, *cmd[1:]]
        elif executable == "pytest":
            cmd = [sys.executable, "-m", "pytest", *cmd[1:]]
        run_env = os.environ.copy()
        run_env.update(env or {})
        run_env.setdefault("PYTHONDONTWRITEBYTECODE", "1")
        try:
            process = await asyncio.create_subprocess_exec(
                *cmd,
                cwd=str(workdir_path),
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.STDOUT,
                env=run_env,
            )
            try:
                stdout, _ = await asyncio.wait_for(
                    process.communicate(), timeout=self.timeout
                )
            except asyncio.TimeoutError:
                process.kill()
                await process.wait()
                return SandboxResult(
                    status="failed",
                    output=f"测试超时（>{self.timeout}s）",
                    exit_code=-1,
                    command=" ".join(cmd),
                )
        except FileNotFoundError as exc:
            return SandboxResult(
                status="skipped", output=f"测试命令不可用: {exc}", exit_code=-1, command=" ".join(cmd)
            )
        except Exception as exc:  # noqa: BLE001 - 沙箱失败统一收敛
            return SandboxResult(
                status="failed", output=f"沙箱执行异常: {exc}", exit_code=-1, command=" ".join(cmd)
            )
        output = (stdout or b"").decode("utf-8", errors="replace")
        if len(output) > self.max_output_chars:
            output = output[: self.max_output_chars] + "\n…（输出已截断）"
        status = "passed" if process.returncode == 0 else "failed"
        return SandboxResult(
            status=status,
            output=output,
            exit_code=int(process.returncode or 0),
            command=" ".join(cmd),
        )


class L2Sandbox:
    """通过 L2 Agent 运行时执行测试（`POST /v1/runs`）。"""

    def __init__(self, client: L2AgentClient, *, model: str | None = None) -> None:
        self.client = client
        self.model = model

    async def run_tests(
        self,
        workdir: str | Path,
        *,
        command: list[str] | None = None,
        trace_id: str | None = None,
    ) -> SandboxResult:
        cmd = " ".join(command or ["pytest", "-q"])
        task = (
            f"在目录 {workdir} 中执行测试命令 `{cmd}`，"
            "如果失败请分析报错原因并用一句话总结失败点。"
        )
        try:
            data = await self.client.run_task(
                task, model=self.model, trace_id=trace_id
            )
        except Exception as exc:  # noqa: BLE001 - L2 不可用时降级为 skipped
            return SandboxResult(status="skipped", output=f"L2 沙箱不可用: {exc}")
        status = "passed" if data.get("status") == "ok" else "failed"
        output = str(data.get("final_answer") or data.get("error") or "")
        return SandboxResult(status=status, output=output, command=cmd)


def build_sandbox(settings: Settings, *, l2_client: L2AgentClient | None = None):
    """按 `settings.sandbox_mode` 创建沙箱实现。"""
    if settings.sandbox_mode == "l2" and l2_client is not None:
        return L2Sandbox(l2_client, model=settings.default_model)
    return LocalSandbox()


__all__ = ["SandboxResult", "LocalSandbox", "L2Sandbox", "build_sandbox"]
