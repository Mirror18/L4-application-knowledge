"""L3 工作流编排适配器（Adapter）：把 L4 通用编排端口转换为 L3 HTTP 契约。

L4 只保留应用 Profile、知识空间、证据、SSE 与数据落库；任务的执行编排
（状态流转、持久化、审批挂起与恢复）由编排后端负责。替换编排引擎时只需
更换本适配器，无需改动 `TaskManager` / Profile。

  L4 TaskManager
      │ TaskOrchestrator 端口
      ▼
  L3TaskOrchestrator（本文件：注册工作流 + 转换调用）
      ▼
  L3 WorkflowRun（状态机 + 持久化 + 审批）
      │ tool 步骤 HTTP 回调
      ▼
  L4 /internal/orchestration/tasks/{execute,finalize}
      │ 执行 Profile（Runtime：步骤 / 证据 / 引用 / 补丁 / SSE）
      ▼
  L4 数据库（应用数据）+ EventStream（前端 SSE）

工作流模板：
- `wf_l4_task`：execute_profile → END（RAG / Research / 无需审批的 Coding）
- `wf_l4_task_approval`：execute_profile → condition → approval_gate → finalize_*
"""

from __future__ import annotations

from typing import Any

from app_server.clients.l3_workflow import L3WorkflowClient
from app_server.config import Settings
from app_server.core.orchestrator.port import (
    OrchestrationOutcome,
    TaskOrchestrator,
    WORKFLOW_APPROVAL,
    WORKFLOW_DIRECT,
)

APPROVAL_STEP_ID = "approval_gate"


def _direct_workflow_yaml(callback_url: str) -> str:
    return f"""name: l4_app_task
version: "1"
description: L4 应用任务编排（回调 L4 执行 Profile）
steps:
  - id: execute_profile
    type: tool
    name: 执行应用 Profile
    timeout_seconds: 900
    idempotency_key: "l4-exec-{{{{ inputs.task_id }}}}"
    params:
      url: "{callback_url}/internal/orchestration/tasks/execute"
      method: POST
      idempotent: true
      args:
        task_id: "{{{{ inputs.task_id }}}}"
        trace_id: "{{{{ inputs.trace_id }}}}"
"""


def _approval_workflow_yaml(callback_url: str) -> str:
    execute_step = f"""  - id: execute_profile
    type: tool
    name: 执行应用 Profile
    timeout_seconds: 900
    idempotency_key: "l4-exec-{{{{ inputs.task_id }}}}"
    params:
      url: "{callback_url}/internal/orchestration/tasks/execute"
      method: POST
      idempotent: true
      args:
        task_id: "{{{{ inputs.task_id }}}}"
        trace_id: "{{{{ inputs.trace_id }}}}"
"""
    # 直接拼接，避免 f-string 里嵌套三引号
    return (
        'name: l4_coding_task\n'
        'version: "1"\n'
        'description: L4 Coding 任务编排（执行 Profile + L3 人工审批）\n'
        'steps:\n'
        + execute_step
        + '  - id: check_approval\n'
        '    type: condition\n'
        '    name: 是否需要审批\n'
        '    expression: "steps.execute_profile.output.requires_approval == True"\n'
        '    params:\n'
        '      on_true: approval_gate\n'
        '      on_false: END\n'
        '  - id: approval_gate\n'
        '    type: approval\n'
        '    name: Coding 补丁审批\n'
        '    description: 由人工确认是否合并 Coding 补丁\n'
        '    reject_target: finalize_reject\n'
        '    params:\n'
        '      title: "Coding 补丁审批"\n'
        '      prompt: "请审查生成的代码补丁并选择批准或拒绝"\n'
        '      payload:\n'
        '        task_id: "{{ inputs.task_id }}"\n'
        '  - id: finalize_approve\n'
        '    type: tool\n'
        '    name: 审批通过后处理\n'
        '    timeout_seconds: 120\n'
        '    next: END\n'
        '    idempotency_key: "l4-final-approve-{{ inputs.task_id }}"\n'
        '    params:\n'
        f'      url: "{callback_url}/internal/orchestration/tasks/finalize"\n'
        '      method: POST\n'
        '      idempotent: true\n'
        '      args:\n'
        '        task_id: "{{ inputs.task_id }}"\n'
        '        decision: approve\n'
        '        comment: "{{ steps.approval_gate.output.comment }}"\n'
        '  - id: finalize_reject\n'
        '    type: tool\n'
        '    name: 审批拒绝后处理\n'
        '    timeout_seconds: 120\n'
        '    next: END\n'
        '    idempotency_key: "l4-final-reject-{{ inputs.task_id }}"\n'
        '    params:\n'
        f'      url: "{callback_url}/internal/orchestration/tasks/finalize"\n'
        '      method: POST\n'
        '      idempotent: true\n'
        '      args:\n'
        '        task_id: "{{ inputs.task_id }}"\n'
        '        decision: reject\n'
        '        comment: "{{ steps.approval_gate.output.comment }}"\n'
    )


class L3TaskOrchestrator:
    """L3 适配器：通过 L3 工作流 API 编排 L4 任务。"""

    def __init__(
        self,
        settings: Settings,
        l3_client: L3WorkflowClient | None,
        *,
        workflow_direct_id: str | None = None,
        workflow_approval_id: str | None = None,
    ) -> None:
        if l3_client is None:
            raise ValueError("L3TaskOrchestrator 需要 L3WorkflowClient")
        self.settings = settings
        self.l3 = l3_client
        # 通用逻辑模式 -> L3 工作流 ID 的映射（适配层职责）
        self.workflow_ids = {
            WORKFLOW_DIRECT: workflow_direct_id or settings.workflow_direct_id,
            WORKFLOW_APPROVAL: workflow_approval_id or settings.workflow_approval_id,
        }
        self._registered = False

    @property
    def callback_url(self) -> str:
        return self.settings.l4_callback_url.rstrip("/")

    def map_workflow_id(self, workflow_id: str) -> str:
        """把通用逻辑模式转换为 L3 注册的工作流 ID。"""
        return self.workflow_ids.get(workflow_id, workflow_id)

    async def ensure_workflows(self) -> None:
        if self._registered:
            return
        await self.l3.register_workflow(
            _direct_workflow_yaml(self.callback_url),
            workflow_id=self.map_workflow_id(WORKFLOW_DIRECT),
        )
        await self.l3.register_workflow(
            _approval_workflow_yaml(self.callback_url),
            workflow_id=self.map_workflow_id(WORKFLOW_APPROVAL),
        )
        self._registered = True

    async def start(
        self, task: Any, *, workflow_id: str, trace_id: str
    ) -> OrchestrationOutcome:
        await self.ensure_workflows()
        inputs = {"task_id": task.id, "trace_id": trace_id}
        # 启动接口会同步推进工作流（Profile 执行 + 可能的审批挂起），给足超时
        started = await self.l3.start_run(
            self.map_workflow_id(workflow_id),
            inputs=inputs,
            trace_id=trace_id,
            parent_span_id=getattr(task, "span_id", None),
            timeout=900.0,
        )
        run_id = str(started.get("run_id") or "") or None
        status = str(started.get("status") or "").upper()
        error: str | None = None
        if run_id and status in {"FAILED", "CANCELLED"}:
            try:
                detail = await self.l3.get_run(run_id, trace_id=trace_id)
            except Exception:  # noqa: BLE001 - 取详情失败不掩盖主状态
                detail = {}
            run = detail.get("run") if isinstance(detail.get("run"), dict) else {}
            error = str(run.get("error") or status)
        return OrchestrationOutcome(run_id=run_id, status=status, error=error)

    async def approve(
        self, task: Any, *, decision: str, comment: str | None
    ) -> None:
        if not getattr(task, "l3_run_id", None):
            raise ValueError(f"任务 {task.id} 缺少 L3 run_id，无法提交审批")
        await self.l3.submit_approval(
            task.l3_run_id,
            APPROVAL_STEP_ID,
            decision=decision,
            comment=comment or "",
            trace_id=task.trace_id,
            parent_span_id=getattr(task, "span_id", None),
            timeout=300.0,
        )

    async def cancel(self, task: Any) -> None:
        if getattr(task, "l3_run_id", None):
            await self.l3.cancel_run(
                task.l3_run_id,
                trace_id=task.trace_id,
                parent_span_id=getattr(task, "span_id", None),
            )


__all__ = [
    "APPROVAL_STEP_ID",
    "L3TaskOrchestrator",
]
