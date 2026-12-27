"""实体 ID 生成：统一前缀 + UUID4 衍生，符合 CONVENTIONS.md 命名约定。"""

from __future__ import annotations

import uuid

PREFIXES = {
    "space": "sp",
    "artifact": "art",
    "chunk": "chk",
    "evidence": "ev",
    "task": "task",
    "step": "step",
    "citation": "cit",
    "patch": "patch",
    "thread": "th",
    "message": "msg",
}


def new_span_id() -> str:
    """生成符合 Trace 契约的 span_id（`sp_<16hex>`）。"""
    return f"sp_{uuid.uuid4().hex[:16]}"


def new_id(kind: str, *, suffix: str | None = None) -> str:
    """生成带业务前缀的实体 ID。

    >>> new_id("space").startswith("sp_")
    True
    """
    prefix = PREFIXES.get(kind, kind)
    if suffix:
        return f"{prefix}_{suffix}"
    return f"{prefix}_{uuid.uuid4().hex[:12]}"
