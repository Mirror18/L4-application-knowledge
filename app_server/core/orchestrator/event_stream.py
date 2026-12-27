"""SSE 事件总线：任务级事件队列与订阅者广播。

设计：
- 每个任务维护一组订阅者队列（`asyncio.Queue`），事件按任务广播；
- 事件同时写入内存环形缓冲（`history`），便于 SSE 断线重连后回放已完成事件；
- 无订阅者时事件仅保留在 history（最多 `max_history` 条），避免内存无限增长。
"""

from __future__ import annotations

import asyncio
from collections import deque
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any, AsyncIterator, Callable


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


@dataclass
class StreamEvent:
    """一条 SSE 事件。"""

    event: str
    data: dict[str, Any] = field(default_factory=dict)
    ts: str = field(default_factory=_now_iso)

    def to_sse(self) -> str:
        import json

        return f"event: {self.event}\ndata: {json.dumps(self.data, ensure_ascii=False)}\n\n"

    def to_dict(self) -> dict[str, Any]:
        return {"event": self.event, "data": self.data, "ts": self.ts}


class EventStream:
    """任务级 SSE 事件总线（单进程内存实现）。"""

    def __init__(
        self,
        *,
        max_history: int = 500,
        publish_hook: Callable[[str, StreamEvent], None] | None = None,
    ) -> None:
        self._subscribers: dict[str, set[asyncio.Queue[StreamEvent]]] = {}
        self._history: dict[str, deque[StreamEvent]] = {}
        self._max_history = max_history
        self._closed: set[str] = set()
        self._publish_hook = publish_hook

    def set_publish_hook(self, publish_hook: Callable[[str, StreamEvent], None] | None) -> None:
        """设置跨节点事件发布回调（如 RabbitMQ）。"""
        self._publish_hook = publish_hook

    # ------------------------------------------------------------------ 发布

    def publish(self, task_id: str, event: str, data: dict[str, Any] | None = None) -> StreamEvent:
        """向任务的所有订阅者广播事件，并追加到历史缓冲。"""
        stream_event = StreamEvent(event=event, data={"task_id": task_id, **(data or {})})
        self._fanout(task_id, stream_event)
        if self._publish_hook is not None:
            try:
                self._publish_hook(task_id, stream_event)
            except Exception:  # noqa: BLE001 - 消息总线失败不阻塞本地事件
                pass
        return stream_event

    def _fanout(self, task_id: str, stream_event: StreamEvent) -> None:
        history = self._history.setdefault(task_id, deque(maxlen=self._max_history))
        history.append(stream_event)
        for queue in list(self._subscribers.get(task_id, set())):
            try:
                queue.put_nowait(stream_event)
            except asyncio.QueueFull:  # pragma: no cover - 队列满时丢弃最旧事件
                try:
                    queue.get_nowait()
                    queue.put_nowait(stream_event)
                except Exception:
                    pass

    def publish_local(
        self,
        task_id: str,
        event: str,
        data: dict[str, Any] | None = None,
        *,
        ts: str | None = None,
    ) -> StreamEvent:
        """仅注入本节点订阅者（用于消费其他节点经 MQ 广播的事件）。"""
        stream_event = StreamEvent(
            event=event,
            data={"task_id": task_id, **(data or {})},
            ts=ts or _now_iso(),
        )
        self._fanout(task_id, stream_event)
        if event == "done":
            self._closed.add(task_id)
            for queue in list(self._subscribers.get(task_id, set())):
                try:
                    queue.put_nowait(StreamEvent(event="__close__"))
                except Exception:
                    pass
        return stream_event

    def close(self, task_id: str, *, event: str = "done", data: dict[str, Any] | None = None) -> None:
        """标记任务事件流结束：广播结束事件并通知所有订阅者。"""
        self.publish(task_id, event, data)
        self._closed.add(task_id)
        for queue in list(self._subscribers.get(task_id, set())):
            try:
                queue.put_nowait(StreamEvent(event="__close__"))
            except Exception:
                pass

    def is_closed(self, task_id: str) -> bool:
        return task_id in self._closed

    # ------------------------------------------------------------------ 订阅

    def history(self, task_id: str) -> list[StreamEvent]:
        return list(self._history.get(task_id, []))

    def replay(self, task_id: str) -> list[dict[str, Any]]:
        return [event.to_dict() for event in self.history(task_id)]

    async def subscribe(
        self,
        task_id: str,
        *,
        replay: bool = True,
        queue_size: int = 200,
    ) -> AsyncIterator[StreamEvent]:
        """订阅任务事件流；可选先回放历史事件，任务关闭后自动结束。"""
        queue: asyncio.Queue[StreamEvent] = asyncio.Queue(maxsize=queue_size)
        if replay:
            for event in self.history(task_id):
                yield event
        if self.is_closed(task_id):
            return
        self._subscribers.setdefault(task_id, set()).add(queue)
        try:
            while True:
                event = await queue.get()
                if event.event == "__close__":
                    return
                yield event
                if self.is_closed(task_id):
                    # 关闭后把队列中剩余事件排空
                    while not queue.empty():
                        remaining = queue.get_nowait()
                        if remaining.event != "__close__":
                            yield remaining
                    return
        finally:
            subscribers = self._subscribers.get(task_id)
            if subscribers and queue in subscribers:
                subscribers.discard(queue)
                if not subscribers:
                    self._subscribers.pop(task_id, None)

    def subscriber_count(self, task_id: str) -> int:
        return len(self._subscribers.get(task_id, set()))

    def clear(self, task_id: str) -> None:
        """清理任务的事件缓冲与订阅（任务结束后释放内存）。"""
        self._history.pop(task_id, None)
        self._closed.discard(task_id)
        self._subscribers.pop(task_id, None)


__all__ = ["EventStream", "StreamEvent"]
