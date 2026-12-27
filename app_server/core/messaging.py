"""RabbitMQ 事件总线：L4 跨节点任务事件广播（SSE 多节点共享）。"""
from __future__ import annotations

import asyncio
import json
import logging
import uuid
from collections.abc import Awaitable, Callable
from typing import Any

import aio_pika

logger = logging.getLogger(__name__)

EVENTS_EXCHANGE = "aicoding.events"
L4_TASK_ROUTING_KEY = "l4.task"
L4_TASK_QUEUE_PREFIX = "l4.task.node"


class RabbitMQEventBus:
    """L4 事件总线：发布/订阅 `l4.task` 路由键的持久化事件。"""

    def __init__(self, url: str) -> None:
        self.url = url
        self.instance_id = uuid.uuid4().hex
        self._connection: aio_pika.RobustConnection | None = None
        self._channel: aio_pika.abc.AbstractRobustChannel | None = None
        self._exchange: aio_pika.abc.AbstractExchange | None = None
        self._queue: aio_pika.abc.AbstractQueue | None = None
        self._consumer_task: asyncio.Task | None = None
        self._lock = asyncio.Lock()

    async def start(
        self,
        on_event: Callable[[dict[str, Any]], Awaitable[None]],
    ) -> None:
        """建立连接并为本节点声明独占队列接收所有 L4 任务事件。"""
        if self._connection is not None and not self._connection.is_closed:
            return
        self._connection = await aio_pika.connect_robust(self.url)
        self._channel = await self._connection.channel()
        await self._channel.set_qos(prefetch_count=100)
        self._exchange = await self._channel.declare_exchange(
            EVENTS_EXCHANGE, aio_pika.ExchangeType.TOPIC, durable=True
        )
        self._queue = await self._channel.declare_queue(
            f"{L4_TASK_QUEUE_PREFIX}.{uuid.uuid4().hex[:8]}",
            durable=False,
            auto_delete=True,
            exclusive=True,
        )
        await self._queue.bind(self._exchange, routing_key=L4_TASK_ROUTING_KEY)

        async def _on_message(message: aio_pika.abc.AbstractIncomingMessage) -> None:
            async with message.process(requeue=False):
                try:
                    payload = json.loads(message.body.decode("utf-8"))
                except (ValueError, UnicodeDecodeError):
                    logger.warning("丢弃非法 L4 MQ 事件")
                    return
                await on_event(payload)

        self._consumer_task = asyncio.create_task(self._queue.consume(_on_message))

    async def stop(self) -> None:
        if self._consumer_task is not None:
            self._consumer_task.cancel()
            try:
                await self._consumer_task
            except (asyncio.CancelledError, Exception):  # noqa: BLE001
                pass
            self._consumer_task = None
        if self._connection is not None:
            await self._connection.close()
        self._connection = None
        self._channel = None
        self._exchange = None
        self._queue = None

    async def publish_task_event(
        self,
        task_id: str,
        event: str,
        data: dict[str, Any],
        ts: str | None = None,
    ) -> None:
        """发布任务事件到 RabbitMQ（失败仅记录日志，不影响本地 SSE）。"""
        if self._exchange is None:
            return
        payload = {"task_id": task_id, "event": event, "data": data, "ts": ts, "origin": self.instance_id}
        body = json.dumps(payload, ensure_ascii=False, default=str).encode("utf-8")
        message = aio_pika.Message(
            body=body,
            content_type="application/json",
            delivery_mode=aio_pika.DeliveryMode.PERSISTENT,
        )
        try:
            async with self._lock:
                await self._exchange.publish(
                    message, routing_key=L4_TASK_ROUTING_KEY
                )
        except Exception:  # noqa: BLE001
            logger.exception("发布 L4 MQ 事件失败")


__all__ = ["RabbitMQEventBus", "EVENTS_EXCHANGE", "L4_TASK_ROUTING_KEY"]
