"""SQLAlchemy 2.0 异步 ORM 实体（与 docs/reference/database-schema.md 对齐）。"""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

from sqlalchemy import (
    Boolean,
    DateTime,
    Float,
    ForeignKey,
    Index,
    Integer,
    Numeric,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column
from pgvector.sqlalchemy import Vector


def utcnow() -> datetime:
    """带 UTC 时区的当前时间。"""
    return datetime.now(timezone.utc)


class Base(DeclarativeBase):
    """全部 ORM 表的声明基类。"""


class SpaceRow(Base):
    """知识空间表。"""

    __tablename__ = "spaces"
    __table_args__ = (Index("idx_spaces_tenant_type", "tenant_id", "space_type"),)

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    name: Mapped[str] = mapped_column(String(128), nullable=False)
    space_type: Mapped[str] = mapped_column(String(32), nullable=False)
    description: Mapped[str | None] = mapped_column(Text, nullable=True)
    tenant_id: Mapped[str] = mapped_column(String(64), default="default", nullable=False)
    is_public: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    embedding_model: Mapped[str] = mapped_column(String(128), default="qwen3-0.6b-embedding", nullable=False)
    embedding_dim: Mapped[int] = mapped_column(Integer, default=1024, nullable=False)
    rerank_enabled: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    rerank_model: Mapped[str] = mapped_column(String(128), default="qwen3-0.6b-rerank", nullable=False)
    retrieval_top_k: Mapped[int] = mapped_column(Integer, default=6, nullable=False)
    chunk_size: Mapped[int] = mapped_column(Integer, default=800, nullable=False)
    chunk_overlap: Mapped[int] = mapped_column(Integer, default=100, nullable=False)
    dense_weight: Mapped[float] = mapped_column(Numeric(3, 2), default=0.50, nullable=False)
    bm25_weight: Mapped[float] = mapped_column(Numeric(3, 2), default=0.50, nullable=False)
    keywords: Mapped[str | None] = mapped_column(String(512), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class ArtifactRow(Base):
    """原始实体资产表（文件 / 网页快照 / 代码文件）。"""

    __tablename__ = "source_artifacts"
    __table_args__ = (Index("idx_artifacts_space_uri", "space_id", "uri"),)

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    space_id: Mapped[str] = mapped_column(
        String(64), ForeignKey("spaces.id", ondelete="CASCADE"), nullable=False
    )
    uri: Mapped[str] = mapped_column(String(1024), nullable=False)
    title: Mapped[str | None] = mapped_column(String(512), nullable=True)
    content_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    raw_content: Mapped[str | None] = mapped_column(Text, nullable=True)
    file_size_bytes: Mapped[int] = mapped_column(Integer, default=0)
    status: Mapped[str] = mapped_column(String(32), default="indexed")
    mime_type: Mapped[str] = mapped_column(String(64), default="text/plain", nullable=False)
    source_url: Mapped[str | None] = mapped_column(String(1024), nullable=True)
    author: Mapped[str | None] = mapped_column(String(128), nullable=True)
    char_count: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    kind: Mapped[str] = mapped_column(String(32), default="document", nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


    @property
    def extra(self) -> dict[str, Any]:
        """边界兼容视图：kind 已平铺为列，此处只读聚合。"""
        return {"kind": self.kind}


class ChunkRow(Base):
    """混合检索切片表：embedding 存于 pgvector `vector` 列（维度随 embedding 模型可配）。"""

    __tablename__ = "chunks"
    __table_args__ = (Index("idx_chunks_space_artifact", "space_id", "artifact_id"),)

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    space_id: Mapped[str] = mapped_column(
        String(64), ForeignKey("spaces.id", ondelete="CASCADE"), nullable=False
    )
    artifact_id: Mapped[str] = mapped_column(
        String(64), ForeignKey("source_artifacts.id", ondelete="CASCADE"), nullable=False
    )
    chunk_index: Mapped[int] = mapped_column(Integer, nullable=False)
    content: Mapped[str] = mapped_column(Text, nullable=False)
    token_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    line_start: Mapped[int | None] = mapped_column(Integer, nullable=True)
    line_end: Mapped[int | None] = mapped_column(Integer, nullable=True)
    embedding: Mapped[list[float]] = mapped_column(Vector(), nullable=False)
    section_title: Mapped[str | None] = mapped_column(String(256), nullable=True)
    chunk_strategy: Mapped[str] = mapped_column(String(32), default="fixed_size", nullable=False)
    prev_chunk_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    next_chunk_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    kind: Mapped[str] = mapped_column(String(32), default="document", nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


    @property
    def extra(self) -> dict[str, Any]:
        """边界兼容视图：kind 已平铺为列，此处只读聚合。"""
        return {"kind": self.kind}


class EvidenceRow(Base):
    """证据条目池：snippet 一旦写入不允许在仓储层更新。"""

    __tablename__ = "evidences"
    __table_args__ = (Index("idx_evidences_uri", "uri"),)

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    space_id: Mapped[str | None] = mapped_column(
        String(64), ForeignKey("spaces.id", ondelete="SET NULL"), nullable=True
    )
    artifact_id: Mapped[str | None] = mapped_column(
        String(64), ForeignKey("source_artifacts.id", ondelete="SET NULL"), nullable=True
    )
    chunk_id: Mapped[str | None] = mapped_column(
        String(64), ForeignKey("chunks.id", ondelete="SET NULL"), nullable=True
    )
    source_type: Mapped[str] = mapped_column(String(32), nullable=False)
    uri: Mapped[str] = mapped_column(String(1024), nullable=False)
    title: Mapped[str] = mapped_column(String(512), nullable=False)
    line_start: Mapped[int | None] = mapped_column(Integer, nullable=True)
    line_end: Mapped[int | None] = mapped_column(Integer, nullable=True)
    snippet: Mapped[str] = mapped_column(Text, nullable=False)
    confidence: Mapped[float] = mapped_column(Float, default=1.0)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class TaskRow(Base):
    """统一任务主表。"""

    __tablename__ = "tasks"
    __table_args__ = (
        Index("idx_tasks_app_status", "app_type", "status"),
        Index("idx_tasks_trace", "trace_id"),
    )

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    app_type: Mapped[str] = mapped_column(String(32), nullable=False)
    title: Mapped[str] = mapped_column(String(256), nullable=False)
    status: Mapped[str] = mapped_column(String(32), default="pending", nullable=False)
    query: Mapped[str] = mapped_column(Text, default="", nullable=False)
    target_space_id: Mapped[str | None] = mapped_column(
        String(64), ForeignKey("spaces.id", ondelete="SET NULL"), nullable=True
    )
    task_mode: Mapped[str] = mapped_column(String(32), default="research", nullable=False)
    max_depth: Mapped[int] = mapped_column(Integer, default=3, nullable=False)
    output_result: Mapped[str | None] = mapped_column(Text, nullable=True)
    total_tokens: Mapped[int] = mapped_column(Integer, default=0)
    input_tokens: Mapped[int] = mapped_column(Integer, default=0)
    output_tokens: Mapped[int] = mapped_column(Integer, default=0)
    total_cost_usd: Mapped[float] = mapped_column(Numeric(10, 6), default=0)
    latency_ms: Mapped[int] = mapped_column(Integer, default=0)
    trace_id: Mapped[str] = mapped_column(String(64), nullable=False)
    span_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    l3_run_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    error_message: Mapped[str | None] = mapped_column(Text, nullable=True)
    is_degraded: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    degraded_reason: Mapped[str | None] = mapped_column(String(256), nullable=True)
    degraded_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class TaskStepRow(Base):
    """任务步骤时序表（SSE 进度驱动）。"""

    __tablename__ = "task_steps"
    __table_args__ = (Index("idx_task_steps_order", "task_id", "step_index"),)

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    task_id: Mapped[str] = mapped_column(
        String(64), ForeignKey("tasks.id", ondelete="CASCADE"), nullable=False
    )
    parent_step_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    step_index: Mapped[int] = mapped_column(Integer, nullable=False)
    step_name: Mapped[str] = mapped_column(String(128), nullable=False)
    step_type: Mapped[str] = mapped_column(String(32), nullable=False)
    status: Mapped[str] = mapped_column(String(32), default="running")
    action_target: Mapped[str | None] = mapped_column(String(256), nullable=True)
    action_result: Mapped[str | None] = mapped_column(Text, nullable=True)
    tokens_used: Mapped[int] = mapped_column(Integer, default=0)
    cost_usd: Mapped[float] = mapped_column(Numeric(10, 6), default=0)
    latency_ms: Mapped[int] = mapped_column(Integer, default=0)
    started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class TaskStepArgumentRow(Base):
    """步骤键值参数表。"""

    __tablename__ = "task_step_arguments"
    __table_args__ = (
        UniqueConstraint("step_id", "direction", "arg_name", name="uq_step_arg"),
    )

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    step_id: Mapped[str] = mapped_column(
        String(64), ForeignKey("task_steps.id", ondelete="CASCADE"), nullable=False
    )
    direction: Mapped[str] = mapped_column(String(8), default="input", nullable=False)
    arg_name: Mapped[str] = mapped_column(String(128), nullable=False)
    arg_type: Mapped[str] = mapped_column(String(32), default="string", nullable=False)
    arg_value: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class TaskParamRow(Base):
    """任务扩展参数键值表（原 input_params 非核心键）。"""

    __tablename__ = "task_params"

    task_id: Mapped[str] = mapped_column(
        String(64), ForeignKey("tasks.id", ondelete="CASCADE"), primary_key=True
    )
    param_key: Mapped[str] = mapped_column(String(128), primary_key=True)
    param_type: Mapped[str] = mapped_column(String(16), default="string", nullable=False)
    param_value: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class TaskDegradationRow(Base):
    """任务降级明细表（原 degraded 数组）。"""

    __tablename__ = "task_degradations"
    __table_args__ = (
        UniqueConstraint("task_id", "seq", name="uq_task_degradation"),
    )

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    task_id: Mapped[str] = mapped_column(
        String(64), ForeignKey("tasks.id", ondelete="CASCADE"), nullable=False
    )
    seq: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    component: Mapped[str] = mapped_column(String(64), nullable=False)
    reason: Mapped[str] = mapped_column(String(256), default="", nullable=False)
    fallback: Mapped[str] = mapped_column(String(64), default="", nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class CitationRow(Base):
    """报告引用关系表。"""

    __tablename__ = "task_citations"
    __table_args__ = (
        UniqueConstraint("task_id", "citation_index", name="uq_task_citation_idx"),
    )

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    task_id: Mapped[str] = mapped_column(
        String(64), ForeignKey("tasks.id", ondelete="CASCADE"), nullable=False
    )
    evidence_id: Mapped[str] = mapped_column(
        String(64), ForeignKey("evidences.id", ondelete="CASCADE"), nullable=False
    )
    citation_index: Mapped[int] = mapped_column(Integer, nullable=False)
    claim_text: Mapped[str | None] = mapped_column(Text, nullable=True)
    is_verified: Mapped[bool] = mapped_column(Boolean, default=True)
    claim_supported: Mapped[bool | None] = mapped_column(Boolean, nullable=True)
    entailment_score: Mapped[float | None] = mapped_column(Numeric(4, 3), nullable=True)
    verifier_model: Mapped[str | None] = mapped_column(String(64), nullable=True)
    entailment_label: Mapped[str | None] = mapped_column(String(32), nullable=True)
    entailment_reason: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class DiffPatchRow(Base):
    """Coding Agent 代码补丁与审查表。"""

    __tablename__ = "diff_patches"
    __table_args__ = (Index("idx_patches_task_file", "task_id", "file_path"),)

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    task_id: Mapped[str] = mapped_column(
        String(64), ForeignKey("tasks.id", ondelete="CASCADE"), nullable=False
    )
    step_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    file_path: Mapped[str] = mapped_column(String(1024), nullable=False)
    original_code_snippet: Mapped[str | None] = mapped_column(Text, nullable=True)
    modified_code_snippet: Mapped[str | None] = mapped_column(Text, nullable=True)
    unified_diff: Mapped[str] = mapped_column(Text, nullable=False)
    sandbox_status: Mapped[str] = mapped_column(String(32), default="pending")
    sandbox_output: Mapped[str | None] = mapped_column(Text, nullable=True)
    retry_count: Mapped[int] = mapped_column(Integer, default=0)
    review_status: Mapped[str] = mapped_column(String(32), default="pending")
    reviewer_comment: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class ChatThreadRow(Base):
    """RAG 会话线程表。"""

    __tablename__ = "chat_threads"

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    title: Mapped[str] = mapped_column(String(256), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class ChatThreadSpaceRow(Base):
    """会话与知识空间多对多关联表。"""

    __tablename__ = "chat_thread_spaces"

    thread_id: Mapped[str] = mapped_column(
        String(64), ForeignKey("chat_threads.id", ondelete="CASCADE"), primary_key=True
    )
    space_id: Mapped[str] = mapped_column(
        String(64), ForeignKey("spaces.id", ondelete="CASCADE"), primary_key=True
    )
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class ChatMessageRow(Base):
    """RAG 会话消息表。"""

    __tablename__ = "chat_messages"
    __table_args__ = (Index("idx_chat_messages_thread", "thread_id", "created_at"),)

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    thread_id: Mapped[str] = mapped_column(
        String(64), ForeignKey("chat_threads.id", ondelete="CASCADE"), nullable=False
    )
    role: Mapped[str] = mapped_column(String(16), nullable=False)
    content: Mapped[str] = mapped_column(Text, nullable=False)
    tokens_used: Mapped[int] = mapped_column(Integer, default=0)
    cost_usd: Mapped[float] = mapped_column(Numeric(10, 6), default=0)
    trace_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


ALL_TABLES = [
    SpaceRow,
    ArtifactRow,
    ChunkRow,
    EvidenceRow,
    TaskRow,
    TaskStepRow,
    TaskStepArgumentRow,
    TaskParamRow,
    TaskDegradationRow,
    CitationRow,
    DiffPatchRow,
    ChatThreadRow,
    ChatThreadSpaceRow,
    ChatMessageRow,
]
