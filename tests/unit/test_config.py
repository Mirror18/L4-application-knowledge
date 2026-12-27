"""L4 配置测试：.env 兜底、环境变量覆盖与 PostgreSQL/pgvector 约束。"""

from __future__ import annotations

from pathlib import Path

import pytest

from app_server.config import Settings, _dotenv_values, load_settings


def test_dotenv_file_provides_local_fallback() -> None:
    env_file = Path(__file__).resolve().parents[2] / ".env"
    assert env_file.is_file()
    values = _dotenv_values()
    assert values["AICODING_L4_DATABASE_URL"].startswith("postgresql+asyncpg://")
    assert values["AICODING_L4_DB_SCHEMA"] == "l4"
    assert values["AICODING_RABBITMQ_URL"].startswith("amqp://")


def test_database_url_must_be_postgresql() -> None:
    with pytest.raises(ValueError):
        Settings(database_url="sqlite+aiosqlite:///./x.db")


def test_embedding_dim_is_configurable() -> None:
    # 维度随 embedding 模型可配（pgvector 列不再钉死 vector(256)）
    assert Settings(embedding_dim=64).embedding_dim == 64
    assert Settings(embedding_dim=256).embedding_dim == 256
    with pytest.raises(ValueError):
        Settings(embedding_dim=0)


def test_env_override_uses_layer_specific_name(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("AICODING_L4_DATABASE_URL", "postgresql+asyncpg://u:p@h:5432/db")
    monkeypatch.setenv("AICODING_L4_DB_SCHEMA", "l4_custom")
    monkeypatch.setenv("AICODING_RABBITMQ_URL", "amqp://u:p@h:5672/")
    settings = load_settings()
    assert settings.database_url == "postgresql+asyncpg://u:p@h:5432/db"
    assert settings.db_schema == "l4_custom"
    assert settings.mq_url == "amqp://u:p@h:5672/"
