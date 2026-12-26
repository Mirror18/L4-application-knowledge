"""
L4 配置管理
读取环境变量与系统默认参数，严格遵守层间契约。
"""

import os
from pathlib import Path
from pydantic import BaseModel, Field

class Settings(BaseModel):
    # 服务监听配置
    host: str = Field(default=os.getenv("HOST", "0.0.0.0"))
    port: int = Field(default=int(os.getenv("PORT", "8400")))
    web_port: int = Field(default=int(os.getenv("WEB_PORT", "8080")))
    
    # 存储配置
    database_url: str = Field(
        default=os.getenv("DATABASE_URL", "sqlite+aiosqlite:///./data/l4_app.db")
    )
    data_dir: Path = Field(
        default=Path(os.getenv("AICODING_DATA_DIR", "./data"))
    )
    
    # 下层服务调用契约 (Integration Contract)
    gateway_url: str = Field(
        default=os.getenv("AICODING_GATEWAY_URL", "http://127.0.0.1:8100/v1")
    )
    gateway_key: str = Field(
        default=os.getenv("AICODING_GATEWAY_KEY", "default_key")
    )
    agent_url: str = Field(
        default=os.getenv("AICODING_AGENT_URL", "http://127.0.0.1:8200")
    )
    workflow_url: str = Field(
        default=os.getenv("AICODING_WORKFLOW_URL", "http://127.0.0.1:8300")
    )
    
    # 全链路追踪 Trace
    trace_dir: Path = Field(
        default=Path(os.getenv("AICODING_TRACE_DIR", "./traces"))
    )

settings = Settings()

# 确保运行时基础目录存在
settings.data_dir.mkdir(parents=True, exist_ok=True)
settings.trace_dir.mkdir(parents=True, exist_ok=True)
