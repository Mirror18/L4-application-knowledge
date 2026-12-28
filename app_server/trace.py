"""Trace 模块：负责生成并传播 X-Trace-Id，将事件以 JSONL 格式写入 $AICODING_TRACE_DIR。

Trace 事件字段严格对齐父仓库 `docs/integration.md` 的 JSONL 契约：
`ts/trace_id/span_id/parent_id/layer/kind/name/model/input_tokens/output_tokens/
cost_usd/latency_ms/status/error/attrs`。
"""

from __future__ import annotations

import json
import threading
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from app_server.config import settings

import logging
logger = logging.getLogger(__name__)

ALLOWED_KINDS = {
    "llm",
    "tool",
    "agent_run",
    "workflow_step",
    "workflow_run",
    "approval",
    "eval",
    "app_task",
}

_KIND_ALIASES = {
    "app_task": "app_task",
    "task": "app_task",
    "retrieval": "tool",
    "search": "tool",
    "fetch": "tool",
    "verify": "tool",
    "sandbox": "tool",
    "llm": "llm",
    "tool": "tool",
    "agent_run": "agent_run",
    "workflow_step": "workflow_step",
    "workflow_run": "workflow_run",
    "approval": "approval",
    "eval": "eval",
}


def new_trace_id() -> str:
    """生成符合约定的 trace_id：tr_<timestamp>_<hex>。"""
    now_str = datetime.now(timezone.utc).strftime("%Y%m%d%H%M%S")
    return f"tr_{now_str}_{uuid.uuid4().hex[:8]}"


def new_span_id() -> str:
    """生成符合约定的 span_id。"""
    return f"sp_{uuid.uuid4().hex[:12]}"


def normalize_kind(kind: str) -> str:
    """把内部事件类型归一化为契约 kind 白名单中的取值。"""
    return _KIND_ALIASES.get(kind, kind if kind in ALLOWED_KINDS else "app_task")


class Tracer:
    """JSONL Trace 写入器。

    可以通过 `Tracer(trace_dir=tmp_path)` 创建隔离实例用于测试。
    """

    def __init__(self, trace_dir: Path | str | None = None) -> None:
        self._trace_dir = Path(trace_dir) if trace_dir is not None else None
        self._lock = threading.Lock()

    @property
    def trace_dir(self) -> Path:
        path = self._trace_dir or settings.trace_dir
        return Path(path)

    @property
    def trace_file(self) -> Path:
        return self.trace_dir / "trace.jsonl"

    def record_event(
        self,
        trace_id: str,
        name: str,
        kind: str = "app_task",
        span_id: str | None = None,
        parent_id: str | None = None,
        model: str | None = None,
        input_tokens: int = 0,
        output_tokens: int = 0,
        cost_usd: float = 0.0,
        latency_ms: int = 0,
        status: str = "ok",
        error: str | None = None,
        attrs: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        """追加一条事件到 trace.jsonl 并返回事件字典。"""
        event = {
            "ts": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
            "trace_id": trace_id,
            "span_id": span_id or new_span_id(),
            "parent_id": parent_id,
            "layer": "L4",
            "kind": normalize_kind(kind),
            "name": name,
            "model": model,
            "input_tokens": input_tokens,
            "output_tokens": output_tokens,
            "cost_usd": cost_usd,
            "latency_ms": latency_ms,
            "status": status,
            "error": error,
            "attrs": attrs or {},
        }
        target = self.trace_file
        import os
        import sys
        use_db = False
        try:
            root = str(Path(__file__).resolve().parents[2])
            if root not in sys.path:
                sys.path.insert(0, root)
            from platform_bridge.trace_client import backend
            use_db = backend() == "db"
        except Exception:  # noqa: BLE001
            use_db = os.environ.get("AICODING_TRACE_BACKEND", "file").lower() == "db"
        if use_db:
            try:
                from platform_bridge.trace_client import write_event
                write_event(event, trace_dir=self.trace_dir)
                return event
            except Exception as exc:  # noqa: BLE001
                logger.warning("event=degrade component=trace_db reason=insert_failed fallback=jsonl trace_id=%s error=%s",
                               trace_id, exc)
                return event
        target.parent.mkdir(parents=True, exist_ok=True)
        line = json.dumps(event, ensure_ascii=False)
        with self._lock:
            with open(target, "a", encoding="utf-8") as handle:
                handle.write(line + "\n")
        return event

    def read_events(self, trace_id: str | None = None) -> list[dict[str, Any]]:
        """读取已落盘的 Trace 事件，可按 trace_id 过滤。"""
        target = self.trace_file
        if not target.exists():
            return []
        events: list[dict[str, Any]] = []
        with open(target, encoding="utf-8") as handle:
            for line in handle:
                line = line.strip()
                if not line:
                    continue
                try:
                    event = json.loads(line)
                except json.JSONDecodeError:
                    continue
                if trace_id is None or event.get("trace_id") == trace_id:
                    events.append(event)
        return events


tracer = Tracer()
