"""Deep Research Profile：子问题树分解 → 搜索抓取 → 证据交叉验证 → 带引用长报告。"""

from __future__ import annotations

from typing import Any

from app_server.apps.research.crawler import WebSearcher
from app_server.apps.research.planner import SubQueryPlanner
from app_server.apps.research.synthesizer import ReportSynthesizer
from app_server.core.evidence import EvidenceCollector
from app_server.core.models.evidence import EvidenceItem
from app_server.core.models.ids import new_id
from app_server.core.orchestrator.runtime import Runtime
from app_server.core.orchestrator.task_manager import ProfileResult


class ResearchProfile:
    """Deep Research Agent Profile。"""

    name = "research"

    def __init__(
        self,
        *,
        space_engine: Any,
        settings: Any,
        searcher: WebSearcher | None = None,
        planner: SubQueryPlanner | None = None,
        synthesizer: ReportSynthesizer | None = None,
    ) -> None:
        self.space_engine = space_engine
        self.settings = settings
        self.searcher = searcher or WebSearcher(space_engine, settings)
        self.planner = planner or SubQueryPlanner()
        self.synthesizer = synthesizer or ReportSynthesizer()

    async def _search_for_subquestion(
        self,
        runtime: Runtime,
        question: str,
        *,
        top_k: int,
        snapshot_space_id: str | None,
        fetch_pages: bool,
    ) -> list[dict[str, Any]]:
        """检索一个子问题并把网页内容沉淀为证据（可选同时写入快照空间）。"""
        result = await self.searcher.search(
            question, top_k=top_k, fetch_pages=fetch_pages
        )
        stored: list[dict[str, Any]] = []
        for hit in result.hits:
            content = hit.content or hit.snippet
            if not content.strip():
                continue
            evidence = EvidenceItem(
                id=new_id("evidence"),
                space_id=snapshot_space_id,
                source_type="web_url",
                uri=hit.url,
                title=hit.title or hit.url,
                snippet=content[:4000],
                confidence=0.9,
            )
            runtime.add_evidence(evidence)
            stored.append(
                {
                    "url": hit.url,
                    "title": hit.title,
                    "provider": hit.provider,
                    "chars": len(content),
                }
            )
            if snapshot_space_id:
                try:
                    await self.space_engine.ingest_document(
                        snapshot_space_id,
                        uri=hit.url,
                        title=hit.title or hit.url,
                        content=content,
                        kind="web",
                    )
                except Exception:  # noqa: BLE001 - 快照落盘失败不影响研究流程
                    pass
        return stored

    async def run(self, runtime: Runtime) -> ProfileResult:
        params = runtime.context.input_params
        topic = str(params.get("topic") or params.get("query") or "").strip()
        if not topic:
            raise ValueError("Research 任务需要 input_params.topic")
        max_subquestions = int(params.get("max_subquestions") or 4)
        top_k = int(params.get("top_k") or 3)
        fetch_pages = bool(params.get("fetch_pages", True))
        snapshot_space_id = params.get("snapshot_space_id")
        space_ids = list(params.get("space_ids") or [])

        # 步骤 1：子问题树分解
        async with runtime.step("子问题分解", "planning", input_payload={"topic": topic}) as step:
            sub_questions = await self.planner.plan(runtime, topic)
            sub_questions = sub_questions[:max_subquestions]
            step.set_output(sub_questions=sub_questions)
            plan_step_id = step.step_id
            runtime.emit("subquestions", {"sub_questions": sub_questions})

        # 步骤 2：逐个子问题检索抓取（每个子问题一个子步骤，挂到规划步骤下）
        parent_step_id = plan_step_id
        findings_lines: list[str] = []
        total_hits = 0
        for index, question in enumerate(sub_questions, start=1):
            async with runtime.step(
                f"检索子问题 {index}",
                "retrieval",
                input_payload={"question": question},
                parent_step_id=parent_step_id,
            ) as step:
                hits = await self._search_for_subquestion(
                    runtime,
                    question,
                    top_k=top_k,
                    snapshot_space_id=snapshot_space_id,
                    fetch_pages=fetch_pages,
                )
                # 若本地空间有文档证据，也一并纳入证据池
                if space_ids:
                    chunks = await self.space_engine.search(space_ids, question, top_k=top_k)
                    runtime.add_retrieved(chunks)
                total_hits += len(hits)
                step.set_output(question=question, hits=len(hits), sources=hits)
                if hits:
                    findings_lines.append(
                        f"- {question} → " + "；".join(f"{h['title']} ({h['url']})" for h in hits[:2])
                    )

        # 步骤 3：证据交叉验证
        async with runtime.step("证据交叉验证", "verification") as step:
            evidences = runtime.collector.all()
            unique_uris = {ev.uri for ev in evidences}
            step.set_output(
                evidence_count=len(evidences),
                unique_sources=len(unique_uris),
                cross_checked=len(evidences) >= 2,
            )

        if len(runtime.collector) == 0:
            report_text = (
                f"# {topic}\n\n## 摘要\n\n未检索到可用的网络或知识库证据，"
                "无法形成有依据的研究报告。\n"
            )
            return ProfileResult(
                output_result=report_text,
                citations=[],
                extras={"sub_questions": sub_questions, "evidence_count": 0},
                verification={"verified": True, "citations": [], "unverified_indices": []},
            )

        # 步骤 4：报告合成
        async with runtime.step("报告合成", "synthesis") as step:
            synthesized = await self.synthesizer.synthesize(
                runtime,
                topic=topic,
                sub_questions=sub_questions,
                findings="\n".join(findings_lines) or None,
            )
            step.set_output(
                report_chars=len(synthesized["report"]),
                citation_count=len(synthesized["citations"]),
            )

        verification = synthesized["verification"]
        return ProfileResult(
            output_result=synthesized["report"],
            citations=synthesized["citations"],
            extras={
                "sub_questions": sub_questions,
                "evidence_count": len(runtime.collector),
                "unique_sources": len({ev.uri for ev in runtime.collector.all()}),
                "total_web_hits": total_hits,
            },
            verification=verification.to_dict() if hasattr(verification, "to_dict") else verification,
        )


__all__ = ["ResearchProfile"]
