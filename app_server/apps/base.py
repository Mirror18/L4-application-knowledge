"""Profile 公共工具：提示词拼装、LLM JSON 解析、引用明细生成。"""

from __future__ import annotations

import json
import re
from typing import Any

from app_server.core.evidence import EvidenceCollector, VerificationReport
from app_server.core.orchestrator.runtime import Runtime

_JSON_BLOCK_RE = re.compile(r"```(?:json)?\s*(.*?)```", re.S)


def parse_json_list(text: str) -> list[Any]:
    """从 LLM 输出中提取 JSON 数组（容忍 markdown 代码围栏与前后废话）。"""
    candidates: list[str] = []
    stripped = (text or "").strip()
    if stripped:
        candidates.append(stripped)
    for match in _JSON_BLOCK_RE.finditer(text or ""):
        candidates.append(match.group(1).strip())
    start = (text or "").find("[")
    end = (text or "").rfind("]")
    if start != -1 and end > start:
        candidates.append(text[start : end + 1])
    for candidate in candidates:
        try:
            parsed = json.loads(candidate)
        except (json.JSONDecodeError, TypeError):
            continue
        if isinstance(parsed, list):
            return parsed
    return []


def parse_json_object(text: str) -> dict[str, Any]:
    """从 LLM 输出中提取 JSON 对象。"""
    candidates: list[str] = []
    stripped = (text or "").strip()
    if stripped:
        candidates.append(stripped)
    for match in _JSON_BLOCK_RE.finditer(text or ""):
        candidates.append(match.group(1).strip())
    start = (text or "").find("{")
    end = (text or "").rfind("}")
    if start != -1 and end > start:
        candidates.append(text[start : end + 1])
    for candidate in candidates:
        try:
            parsed = json.loads(candidate)
        except (json.JSONDecodeError, TypeError):
            continue
        if isinstance(parsed, dict):
            return parsed
    return {}


def build_evidence_prompt(
    collector: EvidenceCollector,
    *,
    max_items: int | None = None,
    max_chars: int = 500,
) -> str:
    """把证据池渲染为提示词证据段（`[n] (uri) 原文` 契约格式）。"""
    return collector.render_context(max_items=max_items, max_chars=max_chars)


def citations_from_report(
    report: VerificationReport,
    *,
    verified_only: bool = False,
) -> list[dict[str, Any]]:
    """把校验报告转换为 `task_citations` 写入所需的字典列表。"""
    items: list[dict[str, Any]] = []
    for citation in report.citations:
        if verified_only and not citation.verified:
            continue
        if citation.evidence_id is None:
            continue
        items.append(
            {
                "evidence_id": citation.evidence_id,
                "citation_index": citation.citation_index,
                "claim_text": citation.claim_text,
                "is_verified": citation.verified,
                "claim_supported": citation.claim_supported,
                "entailment": citation.entailment,
            }
        )
    return items


def append_unverified_marker(text: str, report: VerificationReport) -> str:
    """在文本末尾追加未验证引用提示（用 #n 而非 [n]，避免伪造角标再次出现）。"""
    if not report.unverified_indices:
        return text
    indices = "、".join(f"#{i}" for i in report.unverified_indices)
    return f"{text}\n\n> ⚠️ 以下引用未能通过证据校验，已标记为未验证：{indices}"


async def llm_text(
    runtime: Runtime,
    messages: list[dict[str, Any]],
    *,
    step_name: str,
    temperature: float | None = None,
    max_tokens: int | None = None,
) -> str:
    """调用 LLM 并返回文本内容（自动记录用量）。"""
    result = await runtime.llm_chat(
        messages,
        temperature=temperature,
        max_tokens=max_tokens,
        step_name=step_name,
    )
    return result.content


__all__ = [
    "parse_json_list",
    "parse_json_object",
    "build_evidence_prompt",
    "citations_from_report",
    "append_unverified_marker",
    "llm_text",
]
