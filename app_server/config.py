"""L4 配置管理。

读取环境变量与系统默认参数，严格遵守层间契约。
`Settings` 在每次 `load_settings()` 时重新读取环境变量，便于测试注入。
"""

from __future__ import annotations

import os
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, Field, field_validator

ENV_PREFIX = "AICODING_"


def _dotenv_values() -> dict[str, str]:
    """读取层根目录 .env，作为未显式设置时的本地兜底默认值。"""
    env_file = Path(__file__).resolve().parents[1] / ".env"
    values: dict[str, str] = {}
    if not env_file.is_file():
        return values
    for line in env_file.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        key = key.strip()
        value = value.strip().strip('"').strip("'")
        if key:
            values[key] = value
    return values


_DOTENV: dict[str, str] = _dotenv_values()


def _raw_env(name: str) -> str | None:
    """进程环境变量优先，其次层根目录 .env 兜底。"""
    value = os.getenv(name)
    if value not in (None, ""):
        return value
    dotenv_value = _DOTENV.get(name)
    return dotenv_value if dotenv_value not in (None, "") else None


def _env(name: str, default: str) -> str:
    value = _raw_env(name)
    return value if value not in (None, "") else default


def _env_float(name: str, default: float) -> float:
    raw = _raw_env(name)
    if raw in (None, ""):
        return default
    try:
        return float(raw)
    except ValueError:
        return default


def _env_int(name: str, default: int) -> int:
    raw = _raw_env(name)
    if raw in (None, ""):
        return default
    try:
        return int(raw)
    except ValueError:
        return default


class Settings(BaseModel):
    """L4 运行配置（全部可由环境变量覆盖）。"""

    # 服务监听配置
    host: str = Field(default="0.0.0.0")
    port: int = Field(default=8400)
    web_port: int = Field(default=8080)

    # 存储配置（PostgreSQL + pgvector；schema 由 Flyway 迁移管理）
    database_url: str = Field(
        default="postgresql+asyncpg://aicoding:aicoding@127.0.0.1:55432/aicoding"
    )
    db_schema: str = Field(default="l4")
    data_dir: Path = Field(default=Path("./data"))

    # 下层服务调用契约 (Integration Contract)
    gateway_url: str = Field(default="http://127.0.0.1:8100/v1")
    gateway_key: str = Field(default="")
    agent_url: str = Field(default="http://127.0.0.1:8200")
    workflow_url: str = Field(default="http://127.0.0.1:8300")
    l4_callback_url: str = Field(default="http://127.0.0.1:8400")
    default_model: str = Field(default="qwen3-0.6b")

    # 调用行为
    request_timeout_seconds: float = Field(default=120.0)
    max_retries: int = Field(default=3)
    retry_backoff_seconds: float = Field(default=0.2)

    # 运行模式
    llm_mode: Literal["l1", "mock"] = Field(default="l1")
    sandbox_mode: Literal["l2"] = Field(default="l2")
    search_provider: Literal["auto", "local", "duckduckgo"] = Field(default="auto")
    # 任务编排模式：l3 = 委托 L3 工作流编排（全链路默认）；
    # local = L4 进程内轻量编排，脱离 L3 也可独立运行
    orchestrator_mode: Literal["l3", "local"] = Field(default="l3")
    # L3 适配器注册的工作流 ID（可覆盖以隔离多套 L4 实例）
    workflow_direct_id: str = Field(default="wf_l4_task")
    workflow_approval_id: str = Field(default="wf_l4_task_approval")
    # L2 测试沙箱 MCP 工具名（server.tool 格式）
    sandbox_tool: str = Field(default="test_runner.run_tests")

    # 本地计费折算（与 L1 网关价格表保持一致；本地模型默认 0）
    price_input_per_1m_usd: float = Field(default=0.0)
    price_output_per_1m_usd: float = Field(default=0.0)
    usd_to_rmb_rate: float = Field(default=7.2)

    # 全链路追踪 Trace
    trace_dir: Path = Field(default=Path("./traces"))

    # RabbitMQ（跨节点任务事件广播；为空则仅本节点 SSE）
    mq_url: str | None = Field(default=None)

    # 检索参数
    chunk_size: int = Field(default=800)
    chunk_overlap: int = Field(default=100)
    embedding_dim: int = Field(default=256)
    embedding_model: str = Field(default="")
    embedding_provider: Literal["l1", "hash"] = Field(default="l1")
    allow_hash_fallback: bool = Field(default=False)
    embedding_batch_size: int = Field(default=32)
    retrieval_top_k: int = Field(default=6)
    bm25_k1: float = Field(default=1.5)
    bm25_b: float = Field(default=0.75)
    # 检索策略（默认行为与旧版一致）
    dense_weight: float = Field(default=0.5)
    bm25_weight: float = Field(default=0.5)
    rerank_enabled: bool = Field(default=False)
    rerank_model: str = Field(default="")
    rerank_recall_multiplier: int = Field(default=3)
    # 上下文预算
    model_context_window: int = Field(default=0)
    tokenizer_mode: Literal["l1", "local"] = Field(default="local")
    # 语义校验
    verify_mode: Literal["format", "nli"] = Field(default="nli")
    nli_threshold: float = Field(default=0.5)

    @field_validator("database_url")
    @classmethod
    def _check_database_url(cls, value: str) -> str:
        if not value.startswith(("postgresql+asyncpg://", "postgresql://", "postgres://")):
            raise ValueError("database_url 必须是 PostgreSQL 连接串（postgresql+asyncpg://...）")
        # 统一变量 AICODING_DATABASE_URL 常见形态为 postgresql://，规整为 asyncpg 驱动
        if value.startswith("postgresql://"):
            return "postgresql+asyncpg://" + value[len("postgresql://"):]
        if value.startswith("postgres://"):
            return "postgresql+asyncpg://" + value[len("postgres://"):]
        return value

    @field_validator("embedding_dim")
    @classmethod
    def _check_embedding_dim(cls, value: int) -> int:
        if value <= 0:
            raise ValueError("embedding_dim 必须为正整数")
        return value

    # 联网抓取
    web_fetch_timeout_seconds: float = Field(default=15.0)
    web_fetch_max_bytes: int = Field(default=2_000_000)
    web_fetch_max_chars: int = Field(default=20_000)


def _nacos_mq_url() -> str:
    """微服务模式从 Nacos common.yaml 读取 RabbitMQ URL（未配置 Nacos 时返回空串）。"""
    import sys
    from pathlib import Path as _Path

    _root = str(_Path(__file__).resolve().parents[2])
    if _root not in sys.path:
        sys.path.insert(0, _root)
    from platform_bridge import nacos_config

    return nacos_config.get("aicoding.rabbitmq.url", "")


def _nacos_flat() -> dict:
    """读取 Nacos l4.yaml 扁平配置（未配置 Nacos 返回空字典）。"""
    if not os.environ.get("AICODING_NACOS_SERVER", "").strip():
        return {}
    import sys
    from pathlib import Path as _Path

    _root = str(_Path(__file__).resolve().parents[2])
    if _root not in sys.path:
        sys.path.insert(0, _root)
    from platform_bridge import nacos_config

    return nacos_config.load("l4-app")


def _mixed(name: str, nc: dict, nkey: str, default: str) -> str:
    """env > Nacos > default。"""
    value = _raw_env(name)
    if value not in (None, ""):
        return value
    nval = nc.get(nkey)
    if nval is not None and nval != "":
        return str(nval)
    return default


def _mixed_float(name: str, nc: dict, nkey: str, default: float) -> float:
    try:
        return float(_mixed(name, nc, nkey, str(default)))
    except ValueError:
        return default


def _mixed_int(name: str, nc: dict, nkey: str, default: int) -> int:
    try:
        return int(float(_mixed(name, nc, nkey, str(default))))
    except ValueError:
        return default


def _database_url(nc: dict) -> str:
    """Python L4 DB 连接：显式 env > Nacos common database.async-url/url > 默认值。"""
    env_db = _raw_env("AICODING_L4_DATABASE_URL") or _raw_env("AICODING_DATABASE_URL") or _raw_env("DATABASE_URL")
    if env_db:
        return env_db
    nacos_db = str(nc.get("aicoding.database.async-url") or nc.get("aicoding.database.url") or "").strip()
    if nacos_db:
        if nacos_db.startswith("postgresql://"):
            return "postgresql+asyncpg://" + nacos_db[len("postgresql://"):]
        return nacos_db
    return "postgresql+asyncpg://aicoding:aicoding@127.0.0.1:55432/aicoding"


def load_settings() -> Settings:
    """从环境变量构造 Settings（每次调用重新读取；优先级 env > Nacos l4.yaml/common > 默认值）。"""
    nc = _nacos_flat()
    return Settings(
        host=_env("HOST", "0.0.0.0"),
        port=_env_int("PORT", 8400),
        web_port=_env_int("WEB_PORT", 8080),
        database_url=_database_url(nc),
        db_schema=_mixed("AICODING_L4_DB_SCHEMA", nc, "aicoding.server.db-schema", "l4"),
        data_dir=Path(_env("AICODING_DATA_DIR", "./data")),
        gateway_url=_mixed("AICODING_GATEWAY_URL", nc, "aicoding.gateway-url", "http://127.0.0.1:8100/v1").rstrip("/"),
        gateway_key=_mixed("AICODING_GATEWAY_KEY", nc, "aicoding.gateway-key", ""),
        agent_url=_mixed("AICODING_AGENT_URL", nc, "aicoding.agent-url", "http://127.0.0.1:8200").rstrip("/"),
        workflow_url=_mixed("AICODING_WORKFLOW_URL", nc, "aicoding.workflow-url", "http://127.0.0.1:8300").rstrip("/"),
        l4_callback_url=_mixed("AICODING_L4_CALLBACK_URL", nc, "aicoding.callback-url", "http://127.0.0.1:8400").rstrip("/"),
        default_model=_mixed("AICODING_DEFAULT_MODEL", nc, "aicoding.default-model", "qwen3-0.6b"),
        request_timeout_seconds=_mixed_float("AICODING_REQUEST_TIMEOUT", nc, "aicoding.timeouts.request-timeout-seconds", 120.0),
        max_retries=_mixed_int("AICODING_MAX_RETRIES", nc, "aicoding.timeouts.max-retries", 3),
        retry_backoff_seconds=_env_float("AICODING_RETRY_BACKOFF", 0.2),
        llm_mode=_env("AICODING_LLM_MODE", "l1"),  # type: ignore[arg-type]
        sandbox_mode=_env("AICODING_SANDBOX_MODE", "l2"),  # type: ignore[arg-type]
        search_provider=_env("AICODING_SEARCH_PROVIDER", "auto"),  # type: ignore[arg-type]
        orchestrator_mode=_mixed("AICODING_ORCHESTRATOR_MODE", nc, "aicoding.orchestrator-mode", "l3"),  # type: ignore[arg-type]
        workflow_direct_id=_env("AICODING_L4_WORKFLOW_DIRECT", "wf_l4_task"),
        workflow_approval_id=_env("AICODING_L4_WORKFLOW_APPROVAL", "wf_l4_task_approval"),
        sandbox_tool=_env("AICODING_SANDBOX_TOOL", "test_runner.run_tests"),
        price_input_per_1m_usd=_env_float("AICODING_PRICE_INPUT_PER_1M_USD", 0.0),
        price_output_per_1m_usd=_env_float("AICODING_PRICE_OUTPUT_PER_1M_USD", 0.0),
        usd_to_rmb_rate=_env_float("AICODING_USD_TO_RMB_RATE", 7.2),
        trace_dir=Path(_env("AICODING_TRACE_DIR", "./traces")),
        mq_url=(_raw_env("AICODING_RABBITMQ_URL") or _raw_env("AICODING_MQ_URL") or _nacos_mq_url() or None),
        chunk_size=_mixed_int("AICODING_CHUNK_SIZE", nc, "aicoding.retrieval.chunk-size", 800),
        chunk_overlap=_mixed_int("AICODING_CHUNK_OVERLAP", nc, "aicoding.retrieval.chunk-overlap", 100),
        embedding_dim=_mixed_int("AICODING_EMBEDDING_DIM", nc, "aicoding.retrieval.embedding-dim", 256),
        embedding_model=_mixed("AICODING_EMBEDDING_MODEL", nc, "aicoding.retrieval.embedding-model", ""),
        embedding_provider=_mixed("AICODING_EMBEDDING_PROVIDER", nc, "aicoding.retrieval.embedding-provider", "l1"),  # type: ignore[arg-type]
        allow_hash_fallback=_env("AICODING_ALLOW_HASH_FALLBACK", "false").lower()
        in ("1", "true", "yes"),
        embedding_batch_size=_mixed_int("AICODING_EMBEDDING_BATCH_SIZE", nc, "aicoding.retrieval.embedding-batch-size", 32),
        retrieval_top_k=_mixed_int("AICODING_RETRIEVAL_TOP_K", nc, "aicoding.retrieval.retrieval-top-k", 6),
        bm25_k1=_mixed_float("AICODING_BM25_K1", nc, "aicoding.retrieval.bm25-k1", 1.5),
        bm25_b=_mixed_float("AICODING_BM25_B", nc, "aicoding.retrieval.bm25-b", 0.75),
        dense_weight=_mixed_float("AICODING_DENSE_WEIGHT", nc, "aicoding.retrieval.dense-weight", 0.5),
        bm25_weight=_mixed_float("AICODING_BM25_WEIGHT", nc, "aicoding.retrieval.bm25-weight", 0.5),
        rerank_enabled=_mixed("AICODING_RERANK_ENABLED", nc, "aicoding.rerank.enabled", "false").lower()
        in ("1", "true", "yes"),
        rerank_model=_mixed("AICODING_RERANK_MODEL", nc, "aicoding.rerank.model", ""),
        rerank_recall_multiplier=_mixed_int("AICODING_RERANK_RECALL_MULTIPLIER", nc, "aicoding.rerank.recall-multiplier", 3),
        model_context_window=_mixed_int("AICODING_MODEL_CONTEXT_WINDOW", nc, "aicoding.context.model-context-window", 0),
        tokenizer_mode=_mixed("AICODING_TOKENIZER_MODE", nc, "aicoding.context.tokenizer-mode", "local"),  # type: ignore[arg-type]
        verify_mode=_mixed("AICODING_VERIFY_MODE", nc, "aicoding.verify.mode", "nli"),  # type: ignore[arg-type]
        nli_threshold=_mixed_float("AICODING_NLI_THRESHOLD", nc, "aicoding.verify.nli-threshold", 0.5),
        web_fetch_timeout_seconds=_mixed_float("AICODING_WEB_FETCH_TIMEOUT", nc, "aicoding.timeouts.web-fetch-timeout-seconds", 15.0),
        web_fetch_max_bytes=_env_int("AICODING_WEB_FETCH_MAX_BYTES", 2_000_000),
        web_fetch_max_chars=_env_int("AICODING_WEB_FETCH_MAX_CHARS", 20_000),
    )


def ensure_runtime_dirs(settings_obj: Settings) -> None:
    """确保运行时数据与 Trace 目录存在。"""
    settings_obj.data_dir.mkdir(parents=True, exist_ok=True)
    settings_obj.trace_dir.mkdir(parents=True, exist_ok=True)


settings = load_settings()
