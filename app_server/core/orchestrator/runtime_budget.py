"""Runtime 模型能力探测与上下文预算（缺失时显式降级）。"""

from __future__ import annotations

import logging
from typing import Any

from app_server.core.context_budget import BudgetedContext, build_budget

logger = logging.getLogger(__name__)


class RuntimeBudgetMixin:
    async def ensure_model_capability(self) -> dict[str, Any]:
        """探测模型能力（context_window / max_output_tokens），缺失时显式降级。"""
        if self._capability_checked:
            return self._model_capability or {}
        self._capability_checked = True
        catalog: list[dict[str, Any]] = []
        l1 = getattr(self.clients, "l1", None) or self.clients.llm
        try:
            if hasattr(l1, "model_catalog"):
                catalog = await l1.model_catalog(trace_id=self.trace_id)
        except Exception as exc:  # noqa: BLE001 - 能力探测失败不阻断主流程
            logger.warning(
                "model_capability_probe_failed event=degrade component=context_budget "
                "reason=%s fallback=config_or_default trace_id=%s",
                str(exc)[:200],
                self.trace_id,
            )
        model = self.settings.default_model
        self._model_capability = next(
            (item for item in catalog if str(item.get("id")) == model), {}
        )
        return self._model_capability

    async def prepare_budget(self, *, max_tokens: int | None = None) -> BudgetedContext:
        """构造上下文预算（读 L1 模型窗口，缺失则用配置/默认值并记降级）。"""
        capability = await self.ensure_model_capability()
        budget = build_budget(
            context_window=capability.get("context_length"),
            max_tokens=max_tokens,
            settings=self.settings,
        )
        self.budget = budget
        self._record_degradation(budget.degraded)
        return budget

    def _record_degradation(self, entries: list[dict[str, str]]) -> None:
        for entry in entries:
            if entry not in self.degradation:
                self.degradation.append(entry)
        # 同步到上下文，供 TaskManager 落库（tasks.degraded）
        self.context.extras["degraded"] = list(self.degradation)
        self.emit("degraded", {"entries": list(self.degradation)})
