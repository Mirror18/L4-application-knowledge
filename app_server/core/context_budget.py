"""上下文预算管理（L4 策略层）。

L1 负责提供「模型窗口 / token 计数」能力，本模块负责**策略**：
按优先级把有限的上下文窗口分配给 system / 证据 / 历史 / 当前问题。

降级显性：窗口或计数能力缺失时必须记 warning 日志并标注 `degraded`，
不得静默使用默认值。
"""
from __future__ import annotations

import logging
from dataclasses import dataclass, field
from typing import Any

logger = logging.getLogger(__name__)

# 无模型窗口信息时的默认窗口（配置项 AICODING_MODEL_CONTEXT_WINDOW 可覆盖）
DEFAULT_CONTEXT_WINDOW = 8192
# 输出预留默认值（未显式指定 max_tokens 时）
DEFAULT_OUTPUT_RESERVE = 1024
# 估算：中英文混合场景下约 4 字符 / token
CHARS_PER_TOKEN = 4


def estimate_tokens(text: str) -> int:
    """本地近似 token 估算（字符/4），仅用于无 L1 count_tokens 时的兜底。"""
    if not text:
        return 0
    return max(1, (len(text) + CHARS_PER_TOKEN - 1) // CHARS_PER_TOKEN)


@dataclass
class BudgetedContext:
    """按 token 预算裁剪上下文。"""

    context_window: int
    output_reserve: int = DEFAULT_OUTPUT_RESERVE
    degraded: list[dict[str, str]] = field(default_factory=list)
    # 校准系数：实测 tokens / 估算 tokens，随 L1 返回的 prompt_tokens 调整
    calibration: float = 1.0

    @property
    def input_budget(self) -> int:
        return max(1, self.context_window - self.output_reserve)

    def count(self, text: str) -> int:
        """估算文本 token 数（应用校准系数）。"""
        return int(round(estimate_tokens(text) * self.calibration))

    def trim_evidence(
        self,
        render_fn: Any,
        *,
        budget: int | None = None,
    ) -> str:
        """在给定 token 预算内渲染证据段（render_fn 接受 max_chars 参数）。"""
        limit = budget if budget is not None else max(1, self.input_budget // 2)
        # 以字符预算近似 token 预算：先按 1/1 估算，再收敛
        chars = max(1, int(limit * CHARS_PER_TOKEN / max(self.calibration, 0.1)))
        return render_fn(max_chars=max(64, chars))

    def trim_history(
        self,
        history: list[dict[str, str]],
        *,
        budget: int | None = None,
    ) -> list[dict[str, str]]:
        """按预算保留最近的历史消息（从最新往回累加，超预算即停）。"""
        limit = budget if budget is not None else max(1, self.input_budget // 4)
        kept: list[dict[str, str]] = []
        used = 0
        for message in reversed(history):
            cost = self.count(str(message.get("content") or ""))
            if used + cost > limit:
                break
            kept.append(message)
            used += cost
        kept.reverse()
        return kept

    def check_fits(self, messages: list[dict[str, Any]], *, max_tokens: int | None = None) -> bool:
        """检查消息列表是否落在输入预算内。"""
        total = sum(self.count(str(m.get("content") or "")) for m in messages)
        reserve = max_tokens if max_tokens is not None else self.output_reserve
        return total + reserve <= self.context_window

    def calibrate(self, estimated: int, actual: int) -> None:
        """用 L1 返回的实际 prompt_tokens 校准估算系数（指数平滑）。"""
        if estimated <= 0 or actual <= 0:
            return
        ratio = actual / estimated
        # 限幅避免抖动，平滑更新
        ratio = max(0.25, min(4.0, ratio))
        self.calibration = round(0.7 * self.calibration + 0.3 * ratio, 4)

    def to_dict(self) -> dict[str, Any]:
        return {
            "context_window": self.context_window,
            "output_reserve": self.output_reserve,
            "input_budget": self.input_budget,
            "calibration": self.calibration,
            "degraded": list(self.degraded),
        }


def build_budget(
    *,
    context_window: int | None,
    max_tokens: int | None,
    settings: Any = None,
) -> BudgetedContext:
    """构建预算上下文；窗口缺失时用配置值/默认值并记录降级。"""
    degraded: list[dict[str, str]] = []
    window = context_window
    if not window:
        configured = getattr(settings, "model_context_window", 0) if settings is not None else 0
        if configured:
            window = int(configured)
            degraded.append(
                {
                    "component": "context_budget",
                    "reason": "l1_context_window_missing",
                    "fallback": f"config:{configured}",
                }
            )
            logger.warning(
                "context_budget_degraded event=degrade component=context_budget "
                "reason=l1_context_window_missing fallback=config:%s",
                configured,
            )
        else:
            window = DEFAULT_CONTEXT_WINDOW
            degraded.append(
                {
                    "component": "context_budget",
                    "reason": "l1_context_window_missing",
                    "fallback": f"default:{DEFAULT_CONTEXT_WINDOW}",
                }
            )
            logger.warning(
                "context_budget_degraded event=degrade component=context_budget "
                "reason=l1_context_window_missing fallback=default:%s",
                DEFAULT_CONTEXT_WINDOW,
            )
    reserve = max_tokens if (max_tokens and max_tokens > 0) else DEFAULT_OUTPUT_RESERVE
    if reserve >= window:
        reserve = max(1, window // 4)
    return BudgetedContext(
        context_window=int(window),
        output_reserve=int(reserve),
        degraded=degraded,
    )


__all__ = [
    "BudgetedContext",
    "DEFAULT_CONTEXT_WINDOW",
    "DEFAULT_OUTPUT_RESERVE",
    "build_budget",
    "estimate_tokens",
]
