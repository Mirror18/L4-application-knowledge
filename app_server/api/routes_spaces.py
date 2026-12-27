"""知识空间路由：创建 / 列出 / 详情 / 上传文档 / 挂载代码目录 / 检索。"""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Request
from pydantic import BaseModel, Field

from app_server.api.deps import get_state
from app_server.api.errors import bad_request, not_found
from app_server.core.models.space import SpaceCreate
from app_server.core.spaces.engine import SpaceNotFoundError

router = APIRouter(prefix="/v1/spaces", tags=["spaces"])


class DocumentUpload(BaseModel):
    """上传文档/网页快照请求体。"""

    uri: str = Field(description="文档 URI 或网页 URL")
    title: str | None = None
    content: str = Field(description="文档正文")
    kind: str = Field(default="document", description="document / web / code")


class DirectoryMount(BaseModel):
    """挂载本地代码目录请求体。"""

    directory: str = Field(description="本地目录绝对或相对路径")
    max_files: int = 200
    extensions: list[str] | None = None


class SearchRequest(BaseModel):
    """空间检索请求体。"""

    query: str
    space_ids: list[str] | None = None
    top_k: int = 5


class ReindexRequest(BaseModel):
    """空间重新切块与索引请求体（全部可选，缺省沿用空间/全局配置）。"""

    chunk_size: int | None = Field(default=None, ge=1)
    chunk_overlap: int | None = Field(default=None, ge=0)
    artifact_ids: list[str] | None = None


@router.post("")
async def create_space(payload: SpaceCreate, request: Request) -> Any:
    """创建知识空间。"""
    state = get_state(request)
    try:
        space = await state.space_engine.create_space(payload)
    except Exception as exc:  # noqa: BLE001
        return bad_request(str(exc))
    return space.model_dump(mode="json")


@router.get("")
async def list_spaces(request: Request, tenant_id: str | None = None) -> Any:
    """列出知识空间（含切片/证据统计）。"""
    state = get_state(request)
    spaces = await state.space_engine.list_spaces(tenant_id=tenant_id)
    result = []
    for space in spaces:
        stats = await state.space_engine.space_stats(space.id)
        result.append({**space.model_dump(mode="json"), "stats": stats})
    return {"spaces": result}


@router.get("/{space_id}")
async def get_space(space_id: str, request: Request) -> Any:
    """查询单个空间详情与统计。"""
    state = get_state(request)
    try:
        space = await state.space_engine.get_space(space_id)
    except SpaceNotFoundError as exc:
        return not_found(str(exc), code="space_not_found")
    stats = await state.space_engine.space_stats(space_id)
    return {**space.model_dump(mode="json"), "stats": stats}


@router.delete("/{space_id}")
async def delete_space(space_id: str, request: Request) -> Any:
    """删除知识空间（级联删除其资产/切片/证据）。"""
    state = get_state(request)
    deleted = await state.space_engine.delete_space(space_id)
    if not deleted:
        return not_found(f"知识空间不存在: {space_id}", code="space_not_found")
    return {"id": space_id, "deleted": True}


@router.post("/{space_id}/documents")
async def upload_document(space_id: str, payload: DocumentUpload, request: Request) -> Any:
    """向空间导入一份文档/网页快照（切片 + 向量化入库）。"""
    state = get_state(request)
    try:
        await state.space_engine.get_space(space_id)
    except SpaceNotFoundError as exc:
        return not_found(str(exc), code="space_not_found")
    result = await state.space_engine.ingest_document(
        space_id,
        uri=payload.uri,
        title=payload.title,
        content=payload.content,
        kind=payload.kind,
    )
    return result


@router.post("/{space_id}/mount-directory")
async def mount_directory(space_id: str, payload: DirectoryMount, request: Request) -> Any:
    """把本地代码目录批量导入代码空间。"""
    state = get_state(request)
    try:
        await state.space_engine.get_space(space_id)
    except SpaceNotFoundError as exc:
        return not_found(str(exc), code="space_not_found")
    extensions = None
    if payload.extensions:
        extensions = {
            ext if ext.startswith(".") else f".{ext}" for ext in payload.extensions
        }
    try:
        result = await state.space_engine.ingest_directory(
            space_id,
            payload.directory,
            max_files=payload.max_files,
            extensions=extensions,
        )
    except FileNotFoundError as exc:
        return bad_request(str(exc), code="directory_not_found")
    return result


@router.post("/{space_id}/reindex")
async def reindex_space(
    space_id: str, request: Request, payload: ReindexRequest | None = None
) -> Any:
    """手动触发知识空间重新切块与向量重构（保留 artifact 原文）。"""
    state = get_state(request)
    body = payload or ReindexRequest()
    try:
        return await state.space_engine.reindex_space(
            space_id,
            chunk_size=body.chunk_size,
            chunk_overlap=body.chunk_overlap,
            artifact_ids=body.artifact_ids,
        )
    except SpaceNotFoundError as exc:
        return not_found(str(exc), code="space_not_found")


@router.post("/search")
async def search_spaces(payload: SearchRequest, request: Request) -> Any:
    """在指定空间内执行混合检索（Dense + BM25）。"""
    state = get_state(request)
    if not payload.space_ids:
        spaces = await state.space_engine.list_spaces()
        space_ids = [s.id for s in spaces]
    else:
        space_ids = payload.space_ids
    hits = await state.space_engine.search(space_ids, payload.query, top_k=payload.top_k)
    return {
        "query": payload.query,
        "hits": [
            {
                "chunk_id": h.chunk_id,
                "space_id": h.space_id,
                "uri": h.uri,
                "title": h.title,
                "line_start": h.line_start,
                "line_end": h.line_end,
                "score": h.score,
                "dense_score": h.dense_score,
                "bm25_score": h.bm25_score,
                "content": h.content[:500],
            }
            for h in hits
        ],
    }
