"""报告合成器：证据交叉校验 + 长篇 Markdown 报告撰写。"""

from __future__ import annotations

from typing import Any

from app_server.apps.base import (
    append_unverified_marker,
    build_evidence_prompt,
    citations_from_report,
)
from app_server.core.orchestrator.runtime import Runtime

SYNTHESIS_SYSTEM_PROMPT = (
    "你是资深研究员。请严格依据提供的证据撰写结构化的 Markdown 研究报告。\n"
    "硬性要求：\n"
    "1. 每一个事实性论断后必须紧跟证据角标，如 [1]、[2]，角标只能来自证据列表；\n"
    "2. 严禁编造证据列表中不存在的编号、URL 或行号；\n"
    "3. 证据不足以支撑某小节时，明确写「现有证据不足以判断」；\n"
    "4. 使用中文，包含：## 摘要、## 分节分析、## 结论与建议；\n"
    "5. 输出纯 Markdown，不要复述证据列表。"
)


def build_synthesis_messages(
    topic: str,
    sub_questions: list[str],
    evidence_block: str,
    *,
    findings: str | None = None,
) -> list[dict[str, Any]]:
    questions = "\n".join(f"- {q}" for q in sub_questions) or "- （无）"
    user_parts = [
        f"[[SYNTHESIS]]",
        f"研究主题：{topic}",
        f"子问题：\n{questions}",
    ]
    if findings:
        user_parts.append(f"检索小结：\n{findings}")
    user_parts.append(
        f"证据列表（格式：[序号] (来源) 原文）：\n{evidence_block}\n\n"
        "请基于以上证据撰写研究报告，并确保每个论断带对应 [序号]。"
    )
    return [
        {"role": "system", "content": SYNTHESIS_SYSTEM_PROMPT},
        {"role": "user", "content": "\n\n".join(user_parts)},
    ]


class ReportSynthesizer:
    """把证据池合成为带引用的 Markdown 报告，并做反幻觉校验。"""

    async def synthesize(
        self,
        runtime: Runtime,
        *,
        topic: str,
        sub_questions: list[str],
        findings: str | None = None,
    ) -> dict[str, Any]:
        evidence_block = build_evidence_prompt(runtime.collector)
        messages = build_synthesis_messages(
            topic, sub_questions, evidence_block, findings=findings
        )
        result = await runtime.llm_chat(
            messages, temperature=0.2, max_tokens=1800, step_name="synthesize_report"
        )
        raw = result.content
        cleaned, report = await runtime.verify_and_sanitize(raw)
        final_text = append_unverified_marker(cleaned, report)
        return {
            "report": final_text,
            "raw_report": raw,
            "verification": report,
            "citations": citations_from_report(report, verified_only=False),
        }


__all__ = ["ReportSynthesizer", "SYNTHESIS_SYSTEM_PROMPT", "build_synthesis_messages"]
