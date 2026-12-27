"""Multi-Space RAG Profile：空间路由 → 混合检索 → 带引用生成 → 反幻觉校验。"""

from __future__ import annotations

from typing import Any

from app_server.apps.base import (
    append_unverified_marker,
    build_evidence_prompt,
    citations_from_report,
)
from app_server.apps.rag.router import route_spaces_async
from app_server.core.models.space import SpaceRead
from app_server.core.orchestrator.runtime import Runtime
from app_server.core.orchestrator.task_manager import ProfileResult

SYSTEM_PROMPT = (
    "你是严谨的企业知识库问答助手。只能依据提供的证据回答，禁止编造。\n"
    "要求：\n"
    "1. 每条事实性结论后必须紧跟方括号引用角标，如 [1]、[2]，角标必须来自证据列表；\n"
    "2. 证据不足以回答时，明确说明「知识库中未找到相关依据」；\n"
    "3. 回答使用中文，条理清晰，不要输出证据列表本身。"
)


class RagProfile:
    """多知识空间 RAG 助手。"""

    name = "rag"

    def __init__(self, space_engine: Any, settings: Any) -> None:
        self.space_engine = space_engine
        self.settings = settings

    async def _resolve_spaces(
        self,
        runtime: Runtime,
        space_ids: list[str],
        query: str,
        *,
        auto_route: bool,
    ) -> list[SpaceRead]:
        """解析目标空间：显式指定优先；否则按租户可见空间做语义路由。"""
        if space_ids:
            spaces: list[SpaceRead] = []
            for space_id in space_ids:
                try:
                    spaces.append(await self.space_engine.get_space(space_id))
                except Exception:  # noqa: BLE001 - 忽略不存在或无权访问的空间
                    continue
            return spaces
        if not auto_route:
            return []
        tenant_id = runtime.context.input_params.get("tenant_id") or "default"
        all_spaces = await self.space_engine.list_spaces()
        visible = [
            space
            for space in all_spaces
            if space.is_public or space.tenant_id == tenant_id
        ]
        routed = await route_spaces_async(
            query, visible, embedding_provider=self.space_engine.embedding_provider
        )
        return [item.space for item in routed if item.score > 0.01]

    async def _load_history(self, runtime: Runtime, thread_id: str | None) -> list[dict[str, str]]:
        """加载会话线程历史消息（最多最近 10 条），用于多轮问答。"""
        if not thread_id:
            return []
        from app_server.core.store.repository import Repositories

        async with runtime.database.session() as session:
            messages = await Repositories(session).tasks.list_messages(thread_id)
        return [
            {"role": str(m.role), "content": str(m.content)}
            for m in messages[-10:]
            if m.role in {"user", "assistant"}
        ]

    async def _persist_turn(
        self,
        runtime: Runtime,
        thread_id: str | None,
        query: str,
        answer: str,
    ) -> None:
        """把本轮问答写入会话线程（仅 thread_id 存在且线程真实存在时）。"""
        if not thread_id:
            return
        from app_server.core.store.repository import Repositories

        async with runtime.database.session() as session:
            repos = Repositories(session)
            if await repos.tasks.get_thread(thread_id) is None:
                return
            await repos.tasks.add_message(
                thread_id=thread_id,
                role="user",
                content=query,
                trace_id=runtime.trace_id,
            )
            await repos.tasks.add_message(
                thread_id=thread_id,
                role="assistant",
                content=answer,
                tokens_used=runtime.context.total_tokens,
                cost_usd=runtime.context.total_cost_usd,
                trace_id=runtime.trace_id,
            )

    async def run(self, runtime: Runtime) -> ProfileResult:
        params = runtime.context.input_params
        query = str(params.get("query") or params.get("question") or "").strip()
        if not query:
            raise ValueError("RAG 任务需要 input_params.query")
        top_k = int(params.get("top_k") or self.settings.retrieval_top_k)
        space_ids = list(params.get("space_ids") or [])
        auto_route = bool(params.get("auto_route", True))
        thread_id = params.get("thread_id")
        history = await self._load_history(runtime, thread_id)

        # 步骤 1：空间路由
        async with runtime.step("空间路由", "routing", input_payload={"query": query}) as step:
            spaces = await self._resolve_spaces(
                runtime, space_ids, query, auto_route=auto_route
            )
            step.set_output(
                selected_spaces=[
                    {"id": s.id, "name": s.name, "space_type": s.space_type}
                    for s in spaces
                ]
            )
            runtime.emit(
                "spaces",
                {"selected": [s.id for s in spaces]},
            )

        # 步骤 2：混合检索 → 证据池
        async with runtime.step(
            "混合检索", "retrieval", input_payload={"top_k": top_k}
        ) as step:
            target_ids = [s.id for s in spaces]
            hits = (
                await self.space_engine.search(target_ids, query, top_k=top_k)
                if target_ids
                else []
            )
            evidences = runtime.add_retrieved(hits)
            step.set_output(
                hits=len(hits),
                evidence_count=len(evidences),
                sources=[
                    {
                        "uri": hit.uri,
                        "title": hit.title,
                        "score": hit.score,
                        "line_start": hit.line_start,
                        "line_end": hit.line_end,
                    }
                    for hit in hits
                ],
            )

        if len(runtime.collector) == 0:
            answer = "知识库中未找到相关依据，无法回答该问题。"
            await self._persist_turn(runtime, thread_id, query, answer)
            return ProfileResult(
                output_result=answer,
                citations=[],
                extras={"selected_spaces": [s.id for s in spaces], "evidence_count": 0},
                verification={"verified": True, "citations": [], "unverified_indices": []},
            )

        # 步骤 3：带引用生成
        async with runtime.step("生成回答", "synthesis") as step:
            budget = await runtime.prepare_budget()
            trimmed_history = budget.trim_history(history)
            evidence_block = budget.trim_evidence(
                lambda max_chars: build_evidence_prompt(runtime.collector, max_chars=max_chars)
            )
            messages: list[dict[str, Any]] = [
                {"role": "system", "content": SYSTEM_PROMPT},
                *trimmed_history,
                {
                    "role": "user",
                    "content": (
                        f"[[RAG_ANSWER]]\n问题：{query}\n\n"
                        f"证据列表（格式：[序号] (来源) 原文）：\n{evidence_block}\n\n"
                        "请基于以上证据回答，并在结论后标注对应 [序号]。"
                    ),
                },
            ]
            result = await runtime.llm_chat(messages, temperature=0.1)
            raw_answer = result.content

        # 步骤 4：反幻觉校验与净化
        async with runtime.step("反幻觉校验", "verification") as step:
            cleaned, report = await runtime.verify_and_sanitize(raw_answer)
            final_answer = append_unverified_marker(cleaned, report)
            step.set_output(
                verified=report.verified,
                unverified_indices=report.unverified_indices,
                citation_count=len(report.citations),
                entailment_degraded=report.entailment_degraded,
                degraded=list(runtime.degradation),
            )

        citations = citations_from_report(report, verified_only=False)
        await self._persist_turn(runtime, thread_id, query, final_answer)
        return ProfileResult(
            output_result=final_answer,
            citations=citations,
            extras={
                "selected_spaces": [s.id for s in spaces],
                "evidence_count": len(runtime.collector),
            },
            verification=report.to_dict(),
        )


__all__ = ["RagProfile", "SYSTEM_PROMPT"]
