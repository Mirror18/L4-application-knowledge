"""
Trace 模块：负责生成并传播 X-Trace-Id，将事件以 JSONL 格式写入 $AICODING_TRACE_DIR。
"""

import json
import time
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Optional, Dict, Any

from app_server.config import settings

def new_trace_id() -> str:
    """生成符合约定的 trace_id"""
    now_str = datetime.now(timezone.utc).strftime("%Y%m%d%H%M%S")
    return f"tr_{now_str}_{uuid.uuid4().hex[:8]}"

def new_span_id() -> str:
    """生成符合约定的 span_id"""
    return f"sp_{uuid.uuid4().hex[:12]}"

class Tracer:
    def __init__(self, trace_dir: Optional[Path] = None):
        self.trace_dir = trace_dir or settings.trace_dir
        self.trace_dir.mkdir(parents=True, exist_ok=True)
        self.trace_file = self.trace_dir / "trace.jsonl"

    def record_event(
        self,
        trace_id: str,
        name: str,
        kind: str = "app_task",
        span_id: Optional[str] = None,
        parent_id: Optional[str] = None,
        model: Optional[str] = None,
        input_tokens: int = 0,
        output_tokens: int = 0,
        cost_usd: float = 0.0,
        latency_ms: int = 0,
        status: str = "ok",
        error: Optional[str] = None,
        attrs: Optional[Dict[str, Any]] = None,
    ):
        event = {
            "ts": datetime.now(timezone.utc).isoformat(),
            "trace_id": trace_id,
            "span_id": span_id or new_span_id(),
            "parent_id": parent_id,
            "layer": "L4",
            "kind": kind,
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
        with open(self.trace_file, "a", encoding="utf-8") as f:
            f.write(json.dumps(event, ensure_ascii=False) + "\n")

tracer = Tracer()
