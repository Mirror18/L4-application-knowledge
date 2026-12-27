"""嵌入提供者端口：把文本编码为向量的可替换能力。

- `HashEmbeddingProvider`：本地确定性哈希向量（离线/mock 兜底，非语义）；
- `L1EmbeddingProvider`：调用 L1 网关 `POST /v1/embeddings`（真实语义向量）。

设计约束：
- 维度由 provider 暴露的 `dim` 决定，不再全局硬校验 256；
- 后端不可用时**不静默**兜底：必须打结构化 warning 日志 + 写 degrade Trace + 结果带 `degraded`；
  是否允许回退哈希由 `AICODING_ALLOW_HASH_FALLBACK` 显式控制，生产默认直接报错。
"""
from __future__ import annotations

import logging
from dataclasses import dataclass, field
from typing import Any, Protocol

from app_server.core.spaces.embeddings import embed_text

logger = logging.getLogger(__name__)


class EmbeddingError(Exception):
    """嵌入失败。"""


class EmbeddingProvider(Protocol):
    """嵌入提供者协议。"""

    name: str
    dim: int

    async def embed(self, texts: list[str], *, trace_id: str | None = None) -> list[list[float]]:
        """把一批文本编码为向量。"""
        ...

    async def aclose(self) -> None: ...


@dataclass
class HashEmbeddingProvider:
    """本地哈希嵌入（离线/mock 兜底）。"""

    dim: int = 256
    name: str = "hash"
    degraded: bool = False
    degradation: list[dict[str, str]] = field(default_factory=list)

    async def embed(self, texts: list[str], *, trace_id: str | None = None) -> list[list[float]]:
        return [embed_text(text, self.dim) for text in texts]

    async def aclose(self) -> None:  # pragma: no cover - 无资源
        return None


class L1EmbeddingProvider:
    """通过 L1 网关的 `/v1/embeddings` 生成真实语义向量。"""

    name = "l1"

    def __init__(
        self,
        client: Any,
        *,
        model: str,
        dim: int,
        batch_size: int = 32,
        allow_hash_fallback: bool = False,
        fallback_dim: int | None = None,
        settings: Any = None,
        tracer: Any = None,
        task_id: str | None = None,
    ) -> None:
        self.client = client
        self.model = model
        self.dim = dim
        self.batch_size = max(1, batch_size)
        self.allow_hash_fallback = allow_hash_fallback
        self.fallback_dim = fallback_dim or dim
        self.settings = settings
        self.tracer = tracer
        self.task_id = task_id
        self.degraded = False
        self.degradation: list[dict[str, str]] = []

    async def embed(self, texts: list[str], *, trace_id: str | None = None) -> list[list[float]]:
        if not texts:
            return []
        if not self.model:
            # 未配置 embedding 模型：按显式开关决定是否兜底
            return await self._fallback(texts, reason="embedding_model_not_configured", trace_id=trace_id)
        vectors: list[list[float]] = []
        for start in range(0, len(texts), self.batch_size):
            batch = texts[start : start + self.batch_size]
            try:
                batch_vectors = await self.client.embed(
                    batch, model=self.model, trace_id=trace_id
                )
            except Exception as exc:  # noqa: BLE001 - 统一走降级判定
                return await self._fallback(
                    texts, reason=f"l1_embeddings_failed: {type(exc).__name__}: {exc}", trace_id=trace_id
                )
            if not batch_vectors:
                return await self._fallback(texts, reason="l1_embeddings_empty", trace_id=trace_id)
            vectors.extend(batch_vectors)
        return vectors

    async def _fallback(
        self, texts: list[str], *, reason: str, trace_id: str | None
    ) -> list[list[float]]:
        """降级到哈希嵌入：必须显式允许，且写日志 + Trace + 结果标记。"""
        if not self.allow_hash_fallback:
            logger.error(
                "embedding_failed event=degrade component=embeddings reason=%s "
                "fallback=blocked trace_id=%s",
                reason,
                trace_id,
            )
            raise EmbeddingError(
                f"L1 embeddings 不可用且未允许哈希兜底（{reason}）；"
                "如仅测试/演示，请设置 AICODING_ALLOW_HASH_FALLBACK=true"
            )
        logger.warning(
            "embedding_degraded event=degrade component=embeddings reason=%s "
            "fallback=hash trace_id=%s task_id=%s",
            reason,
            trace_id,
            self.task_id,
        )
        self.degraded = True
        entry = {"component": "embeddings", "reason": reason, "fallback": "hash"}
        if entry not in self.degradation:
            self.degradation.append(entry)
        if self.tracer is not None:
            try:
                self.tracer.trace(
                    "degrade.embeddings",
                    kind="tool",
                    status="degraded",
                    attrs={"reason": reason, "fallback": "hash", "task_id": self.task_id},
                    trace_id=trace_id,
                )
            except Exception:  # noqa: BLE001 - 埋点失败不影响主流程
                logger.debug("degrade trace 写入失败", exc_info=True)
        return [embed_text(text, self.fallback_dim) for text in texts]

    async def aclose(self) -> None:  # pragma: no cover - 由客户端集合统一关闭
        return None


def build_embedding_provider(
    settings: Any,
    *,
    l1_client: Any = None,
    tracer: Any = None,
    task_id: str | None = None,
) -> EmbeddingProvider:
    """按配置构建嵌入提供者。

    无 L1 客户端（或 mock 模式）时只能返回哈希实现；该降级必须显式标记并打日志。
    """
    if settings.embedding_provider == "hash" or settings.llm_mode == "mock":
        return HashEmbeddingProvider(dim=settings.embedding_dim)
    if l1_client is None:
        logger.warning(
            "embedding_degraded event=degrade component=embeddings "
            "reason=no_l1_client fallback=hash"
        )
        return HashEmbeddingProvider(dim=settings.embedding_dim, degraded=True, degradation=[
            {"component": "embeddings", "reason": "no_l1_client", "fallback": "hash"}
        ])
    return L1EmbeddingProvider(
        l1_client,
        model=settings.embedding_model,
        dim=settings.embedding_dim,
        batch_size=settings.embedding_batch_size,
        allow_hash_fallback=settings.allow_hash_fallback,
        fallback_dim=settings.embedding_dim,
        settings=settings,
        tracer=tracer,
        task_id=task_id,
    )


__all__ = [
    "EmbeddingError",
    "EmbeddingProvider",
    "HashEmbeddingProvider",
    "L1EmbeddingProvider",
    "build_embedding_provider",
]
