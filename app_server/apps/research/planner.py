"""子问题分解（Sub-query Planner）：把研究主题拆解为子问题树。"""

from __future__ import annotations

from typing import Any

from app_server.apps.base import parse_json_list
from app_server.core.orchestrator.runtime import Runtime

PLANNER_PROMPT = """[[PLAN_SUBQUESTIONS]]
你是研究规划助手。请把下面的研究主题拆解为 3-5 个互不重叠、可独立检索验证的子问题。

主题：{topic}

输出要求：只输出一个 JSON 字符串数组，每个元素是一个中文问句，不要输出其他任何文字。
例如：["子问题一？", "子问题二？", "子问题三？"]"""


def _fallback_subquestions(topic: str, max_items: int = 4) -> list[str]:
    """LLM 输出不可解析时的确定性兜底拆解。"""
    return [
        f"{topic} 的核心概念与背景是什么？",
        f"{topic} 的关键方法与现状有哪些？",
        f"{topic} 的典型应用场景与案例有哪些？",
        f"{topic} 的风险、局限与趋势是什么？",
    ][:max_items]


class SubQueryPlanner:
    """把主题拆解为子问题列表（带 LLM + 兜底）。"""

    def __init__(self, *, max_subquestions: int = 5) -> None:
        self.max_subquestions = max_subquestions

    async def plan(self, runtime: Runtime, topic: str) -> list[str]:
        messages = [
            {
                "role": "system",
                "content": "你是严谨的研究规划助手，只输出 JSON 字符串数组。",
            },
            {"role": "user", "content": PLANNER_PROMPT.format(topic=topic)},
        ]
        result = await runtime.llm_chat(messages, temperature=0.2, step_name="plan_subquestions")
        parsed = [str(item).strip() for item in parse_json_list(result.content) if str(item).strip()]
        if not parsed:
            parsed = _fallback_subquestions(topic, self.max_subquestions)
        return parsed[: self.max_subquestions]


__all__ = ["SubQueryPlanner", "PLANNER_PROMPT", "_fallback_subquestions"]
