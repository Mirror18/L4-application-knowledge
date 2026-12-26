"""
FastAPI 核心应用工厂
"""

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
import uuid

from app_server.config import settings
from app_server.trace import tracer

def create_app() -> FastAPI:
    app = FastAPI(
        title="AICoding L4 Application & Knowledge Layer",
        description="Unified Platform for Deep Research, Coding Agent, and Multi-Space RAG",
        version="0.1.0",
    )

    # 跨域设置
    app.add_middleware(
        CORSMiddleware,
        allow_origins=["*"],
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    @app.middleware("http")
    async def trace_middleware(request: Request, call_next):
        # 读取或生成 X-Trace-Id
        trace_id = request.headers.get("X-Trace-Id")
        if not trace_id:
            trace_id = f"tr_{uuid.uuid4().hex[:12]}"
        request.state.trace_id = trace_id
        
        response = await call_next(request)
        response.headers["X-Trace-Id"] = trace_id
        return response

    @app.get("/healthz", tags=["System"])
    async def healthz():
        """契约健康检查端点"""
        return {"status": "ok"}

    return app

app = create_app()
