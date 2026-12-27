"""离线 Mock LLM 客户端：不依赖 L1 网关即可完成演示与单测。

它只基于提示词中出现的证据条目（形如 ``[1] (uri) 文本``）组织回答，
不会凭空编造来源，因此也可以作为反幻觉流程的确定性替身。
"""

from __future__ import annotations

import json
import re
from typing import Any

from app_server.clients.l1_gateway import LLMResult

_EVIDENCE_LINE_RE = re.compile(r"^\[(\d+)\]\s*\(([^)]+)\)\s*(.*)$")
_TAG_RE = re.compile(r"\[\[([A-Z_]+)\]\]")


class MockLLMClient:
    """确定性 Mock LLM（实现 LLMClient 协议）。"""

    def __init__(self) -> None:
        self.calls: int = 0

    async def aclose(self) -> None:  # pragma: no cover - 无需释放资源
        return None

    def _last_user(self, messages: list[dict[str, Any]]) -> str:
        for message in reversed(messages):
            if message.get("role") == "user":
                return str(message.get("content") or "")
        return ""

    @staticmethod
    def _evidences(text: str) -> list[tuple[int, str, str]]:
        items: list[tuple[int, str, str]] = []
        for line in text.splitlines():
            match = _EVIDENCE_LINE_RE.match(line.strip())
            if match:
                items.append((int(match.group(1)), match.group(2), match.group(3).strip()))
        return items

    def _plan_subquestions(self, prompt: str) -> str:
        topic_match = re.search(r"主题[:：]\s*(.+)", prompt)
        topic = (topic_match.group(1).strip() if topic_match else "该主题").strip()
        questions = [
            f"{topic} 的核心概念与背景是什么？",
            f"{topic} 的关键方法与现状有哪些？",
            f"{topic} 的风险、局限与趋势是什么？",
        ]
        return json.dumps(questions, ensure_ascii=False)

    def _rag_answer(self, prompt: str) -> str:
        evidences = self._evidences(prompt)
        if not evidences:
            return "知识库中未找到相关依据，无法回答该问题。"
        lines = []
        for idx, _uri, snippet in evidences[:4]:
            summary = snippet.replace("\n", " ").strip()
            if len(summary) > 160:
                summary = summary[:160] + "…"
            lines.append(f"- {summary} [{idx}]")
        return "\n".join(lines)

    def _synthesis(self, prompt: str) -> str:
        evidences = self._evidences(prompt)
        if not evidences:
            return "（当前没有可用证据，无法给出有依据的结论。）"
        lines = ["## 摘要", ""]
        lines.append(
            f"围绕主题收集到 {len(evidences)} 条证据，以下为基于证据的分节分析。"
        )
        lines.extend(["", "## 分节分析", ""])
        for idx, uri, snippet in evidences[:6]:
            summary = snippet.replace("\n", " ").strip()
            if len(summary) > 120:
                summary = summary[:120] + "…"
            lines.append(f"- {summary} [{idx}]（来源：{uri}）")
        lines.extend(["", "## 结论与建议", ""])
        lines.append(f"以上共引用 {min(len(evidences), 6)} 条证据，均已通过证据池校验。")
        return "\n".join(lines)

    _FIX_RE = re.compile(r"`([^`]+)`\s*改为\s*`([^`]+)`")

    def _coding_patch(self, prompt: str) -> str:
        """确定性代码修改：优先按指令中的 `A` 改为 `B` 替换，其次删除 `# BUG` 标记行。"""
        current = ""
        match = re.search(r"CURRENT_FILE:\s*(.*?)(?:\nFILE_END|\Z)", prompt, re.S)
        if match:
            current = match.group(1).strip("\n")
        if not current:
            return json.dumps({"new_content": ""}, ensure_ascii=False)

        instruction_match = re.search(r"修改要求[:：]\s*(.*?)(?:\n\n|\Z)", prompt, re.S)
        instruction = instruction_match.group(1) if instruction_match else ""
        new_content = current
        replaced = False
        for old, new in self._FIX_RE.findall(instruction):
            if old in new_content:
                new_content = new_content.replace(old, new)
                replaced = True
        if not replaced:
            lines = [line for line in new_content.splitlines() if not line.strip().startswith("# BUG")]
            if len(lines) != len(new_content.splitlines()):
                new_content = "\n".join(lines)
                replaced = True
        if not replaced:
            new_content = new_content.rstrip("\n") + "\n# patched by MockLLM"
        return json.dumps({"new_content": new_content}, ensure_ascii=False)

    async def chat(
        self,
        messages: list[dict[str, Any]],
        *,
        model: str | None = None,
        temperature: float | None = None,
        max_tokens: int | None = None,
        trace_id: str | None = None,
        parent_span_id: str | None = None,
    ) -> LLMResult:
        self.calls += 1
        prompt = self._last_user(messages)
        tags = _TAG_RE.findall(prompt)
        if "PLAN_SUBQUESTIONS" in tags:
            content = self._plan_subquestions(prompt)
        elif "CODING_PATCH" in tags:
            content = self._coding_patch(prompt)
        elif "RAG_ANSWER" in tags:
            content = self._rag_answer(prompt)
        elif "SYNTHESIS" in tags:
            content = self._synthesis(prompt)
        else:
            content = f"Mock 回答：{prompt[:80]}"
        prompt_tokens = max(1, len(prompt) // 4)
        completion_tokens = max(1, len(content) // 4)
        return LLMResult(
            content=content,
            model=model or "mock-llm",
            prompt_tokens=prompt_tokens,
            completion_tokens=completion_tokens,
            cost_usd=0.0,
            latency_ms=1,
            raw={"mock": True},
        )
